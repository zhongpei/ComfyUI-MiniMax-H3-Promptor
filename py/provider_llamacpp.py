"""
ComfyUI-Minimax-H3-Promptor
This custom node for ComfyUI provides automation suite for generating MiniMax H3 prompts.

This integration script follows GPL-3.0 License.
When using or modifying this code, please respect both the original model licenses
and this integration's license terms.

Source: https://github.com/1038lab/ComfyUI-MiniMax-H3-Promptor
"""

import re

import requests
import time

from .provider_openai import OpenAIProvider, REQUEST_TIMEOUT, MAX_RETRIES, RETRY_DELAY
from .provider_base import LLMResponse
from .utils import log_debug, log_error, log_warning


# Qwen-style hidden chain-of-thought block emitted inside "content" when
# reasoning_format is "none" (llama.cpp inlines the thinking text).
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class LlamaCppProvider(OpenAIProvider):
    """
    llama.cpp server provider (OpenAI-compatible /v1/chat/completions).

    Same wire format as OpenAI, with two llama.cpp specifics:
    - No API key required.
    - Thinking models (e.g. Qwen3.5) keep their hidden reasoning, but it runs
      on a separate token allowance (reasoning_budget) added on top of the
      node's max_tokens, so thinking never consumes the output budget.
      Whatever thinking the server emits (reasoning_content field or an
      inlined <think> block) is separated into LLMResponse.reasoning and
      never counts as output.
    """

    def __init__(
        self,
        api_base: str = "http://127.0.0.1:8001/v1",
        reasoning_budget: int = 2048,
        **kwargs,
    ):
        # llama.cpp server doesn't use API keys
        super().__init__(
            api_base=api_base or "http://127.0.0.1:8001/v1",
            api_key="",
            **kwargs,
        )
        # Token allowance for hidden chain-of-thought, separate from the
        # max_tokens output budget the node sends.
        try:
            self.reasoning_budget = max(0, int(reasoning_budget))
        except (TypeError, ValueError):
            self.reasoning_budget = 2048

    def chat(
        self,
        system_prompt: str,
        user_message: str,
        base64_images: list[str | dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        model: str | None = None,
    ) -> LLMResponse:
        """Send a chat completion request to a llama.cpp server."""
        model_name = self.get_model(model)
        url = f"{self.api_base}/chat/completions"

        if base64_images:
            if isinstance(base64_images[0], dict):
                # v1.3 VisionOrchestrator sends an interleaved sequence so
                # each image stays associated with its positional instruction.
                user_content = []
                for item in base64_images:
                    if "text" in item:
                        user_content.append({"type": "text", "text": item["text"]})
                    elif "image" in item:
                        user_content.append({
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{item['image']}"
                            },
                        })
            else:
                # Legacy flat mode remains supported for the classic Vision
                # Analyzer and existing workflows.
                user_content = [{"type": "text", "text": user_message}]
                for img_b64 in base64_images:
                    user_content.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}
                    })
        else:
            user_content = user_message

        payload = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            # Output budget: the node's max_tokens is reserved for content
            # only; thinking gets its own separate allowance on top.
            "max_tokens": max_tokens + self.reasoning_budget,
            # Thinking stays enabled but is capped at its own budget.
            # Newer llama.cpp builds honor reasoning_budget_tokens
            # (N = max thinking tokens); older builds ignore it (harmless).
            "reasoning_format": "none",
            "reasoning_budget_tokens": self.reasoning_budget,
        }

        log_debug(f"llama.cpp request → {url} | model={model_name} | temp={temperature}")

        for attempt in range(MAX_RETRIES + 1):
            try:
                response = requests.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "Connection": "close",
                    },
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                )

                if response.status_code >= 500:
                    if attempt < MAX_RETRIES:
                        log_warning(
                            f"llama.cpp server error {response.status_code}, "
                            f"retrying in {RETRY_DELAY}s..."
                        )
                        time.sleep(RETRY_DELAY)
                        continue
                    detail = response.text[:500].strip()
                    return LLMResponse(
                        error=(
                            f"llama.cpp server error (HTTP {response.status_code})"
                            + (f": {detail}" if detail else ".")
                        ),
                        model=model_name,
                    )

                if not response.ok:
                    return LLMResponse(
                        error=f"llama.cpp HTTP {response.status_code}: {response.text[:200]}",
                        model=model_name,
                    )

                # Parse successful response
                data = response.json()
                choices = data.get("choices", [])
                if not choices:
                    return LLMResponse(
                        error="No choices in llama.cpp response.",
                        model=model_name,
                    )

                message = choices[0].get("message", {})
                content = message.get("content", "") or ""
                finish_reason = choices[0].get("finish_reason")
                usage = data.get("usage", {})

                # Keep thinking strictly separate from the output. Whatever the
                # server produces (reasoning_content field or an inlined <think>
                # block) goes into LLMResponse.reasoning, never into content.
                reasoning_parts = []
                for reasoning_key in ("reasoning_content", "reasoning", "thinking"):
                    if message.get(reasoning_key):
                        reasoning_parts.append(str(message[reasoning_key]))
                if content:
                    match = _THINK_BLOCK.search(content)
                    if match:
                        reasoning_parts.append(match.group(0))
                        content = _THINK_BLOCK.sub("", content).strip()
                reasoning = "\n".join(reasoning_parts).strip()

                if reasoning:
                    log_warning(
                        f"Server produced {len(reasoning)} chars of thinking "
                        f"(budget: {self.reasoning_budget} tokens). Older llama.cpp "
                        f"builds ignore per-request budgets; restart llama-server "
                        f"with --reasoning-budget {self.reasoning_budget} to cap it."
                    )

                if not content:
                    if finish_reason == "length":
                        return LLMResponse(
                            error=(
                                f"Response cut off after {max_tokens + self.reasoning_budget} "
                                f"tokens (thinking exceeded its budget). Restart llama-server "
                                f"with --reasoning-budget {self.reasoning_budget} to cap thinking."
                            ),
                            model=model_name,
                            usage=usage,
                            reasoning=reasoning,
                        )
                    return LLMResponse(
                        error=(
                            "Empty response from llama.cpp server. Restart llama-server "
                            f"with --reasoning-budget {self.reasoning_budget} to cap thinking."
                        ),
                        model=model_name,
                        usage=usage,
                        reasoning=reasoning,
                    )

                log_debug(
                    f"llama.cpp response ← {len(content)} chars | "
                    f"reasoning={len(reasoning)} chars | "
                    f"tokens: {usage.get('total_tokens', '?')}"
                )

                return LLMResponse(
                    content=content,
                    reasoning=reasoning,
                    model=data.get("model", model_name),
                    usage=usage,
                )

            except requests.exceptions.Timeout:
                if attempt < MAX_RETRIES:
                    log_warning(f"llama.cpp timed out, retrying in {RETRY_DELAY}s...")
                    time.sleep(RETRY_DELAY)
                    continue
                return LLMResponse(
                    error=f"llama.cpp request timed out after {REQUEST_TIMEOUT}s. "
                          f"The model may still be loading.",
                    model=model_name,
                )

            except requests.exceptions.ConnectionError:
                return LLMResponse(
                    error=f"Cannot connect to llama.cpp server at {self.api_base}. "
                          f"Is it running? Start it with: llama-server -m model.gguf --port 8001",
                    model=model_name,
                )

            except Exception as e:
                return LLMResponse(
                    error=f"Unexpected llama.cpp error: {str(e)}",
                    model=model_name,
                )

        return LLMResponse(error="Max retries exceeded.", model=model_name)

    def is_available(self) -> bool:
        """Check if the llama.cpp server is running and reachable."""
        try:
            # llama.cpp server exposes a lightweight /health endpoint
            health_base = (
                self.api_base[:-3]
                if self.api_base.endswith("/v1")
                else self.api_base
            )
            response = requests.get(
                f"{health_base}/health",
                timeout=5,
            )
            if response.ok:
                return True
            if response.status_code == 503:
                log_error(
                    f"llama.cpp server at {self.api_base} is still loading "
                    f"the model, please wait."
                )
            else:
                log_error(
                    f"llama.cpp server unhealthy at {self.api_base}: "
                    f"{response.status_code} {response.text[:100]}"
                )
            return False
        except requests.exceptions.ConnectionError:
            log_error(
                f"Cannot connect to llama.cpp server at {self.api_base}. "
                f"Is it running? Start it with: llama-server -m model.gguf --port 8001"
            )
            return False
        except Exception:
            return False
