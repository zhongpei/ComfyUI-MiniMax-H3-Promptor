from __future__ import annotations

import importlib
import unittest
from unittest.mock import patch

import tests  # noqa: F401  # Ensures the ComfyUI import shims run under discovery.


provider_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.provider_llamacpp"
)
LlamaCppProvider = provider_module.LlamaCppProvider


class _Response:
    status_code = 200
    ok = True

    @staticmethod
    def json():
        return {
            "model": "vision-model",
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 2},
        }


class LlamaCppImageTransportTests(unittest.TestCase):
    def test_interleaves_text_and_reference_image_as_openai_parts(self):
        provider = LlamaCppProvider(
            api_base="http://192.168.2.60:8001/v1",
            model="vision-model",
            reasoning_budget=17,
        )

        with patch.object(provider_module.requests, "post", return_value=_Response()) as post:
            response = provider.chat(
                system_prompt="system",
                user_message="unused",
                base64_images=[
                    {"text": "<Picture 1> is a character reference."},
                    {"image": "encoded-image"},
                ],
                temperature=0.2,
                max_tokens=101,
            )

        self.assertTrue(response.success)
        payload = post.call_args.kwargs["json"]
        user_content = payload["messages"][1]["content"]
        self.assertEqual(user_content[0], {"type": "text", "text": "<Picture 1> is a character reference."})
        self.assertEqual(user_content[1]["type"], "image_url")
        self.assertEqual(
            user_content[1]["image_url"]["url"],
            "data:image/jpeg;base64,encoded-image",
        )
        self.assertEqual(payload["max_tokens"], 118)
        self.assertEqual(payload["reasoning_budget_tokens"], 17)


if __name__ == "__main__":
    unittest.main()
