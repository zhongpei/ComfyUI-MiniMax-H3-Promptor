"""ComfyUI wrapper for the multi-scene Promptor deep module."""

from __future__ import annotations

import json

from .config_manager import get_config_manager
from .multi_scene import (
    CONTINUITY_MODES,
    PROMPT_FORMATS,
    MultiSceneGenerationError,
    MultiScenePromptEngine,
    _unwrap_scalar,
)
from .utils import _create_provider, log_error


def _provider_choices() -> tuple[list[str], str]:
    try:
        config = get_config_manager().load()
        choices = []
        default_key = config.get("defaults", {}).get("promptor_provider", "")
        default_choice = ""
        for key, provider in config.get("providers", {}).items():
            if provider.get("enabled", True) is False:
                continue
            name = str(provider.get("name", key))
            model = str(provider.get("model", ""))
            label = f"{name} ({model})" if model else name
            choices.append(label)
            if key == default_key:
                default_choice = label
        choices = sorted(set(choices), key=str.lower)
        if not choices:
            choices = ["No Provider Configured"]
        return choices, default_choice if default_choice in choices else choices[0]
    except Exception:
        return ["Error Loading Providers"], "Error Loading Providers"


class H3_MultiScene_Promptor:
    """Generate a common production bible and render-ready scene prompts."""

    # The Reference Board emits an OUTPUT_IS_LIST image stream.  Receiving the
    # complete stream in one call is essential: expanding it would create one
    # independent story for every image and lose the category mapping.
    INPUT_IS_LIST = True

    @classmethod
    def INPUT_TYPES(cls):
        providers, default_provider = _provider_choices()
        return {
            "required": {
                "description": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "tooltip": "Theme or screenplay brief for the complete story.",
                    },
                ),
                "total_duration": (
                    "FLOAT",
                    {
                        "default": 5.0,
                        "min": 4.0,
                        "max": 480.0,
                        "step": 0.5,
                        "tooltip": "Total timeline duration. Segment durations must sum to this value.",
                    },
                ),
                "segment_count": (
                    "INT",
                    {
                        "default": 1,
                        "min": 1,
                        "max": 32,
                        "step": 1,
                        "tooltip": "Used only when segment_durations and segment_briefs are empty.",
                    },
                ),
                "segment_durations": (
                    "STRING",
                    {
                        "default": "5",
                        "tooltip": "Comma-separated seconds, e.g. 6,8,5. Each segment is 4-15 seconds.",
                    },
                ),
                "segment_briefs": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "tooltip": "One concrete dramatic requirement per line, in segment order.",
                    },
                ),
                "continuity_mode": (
                    list(CONTINUITY_MODES),
                    {
                        "default": "Continuous",
                        "tooltip": "Continuous carries the previous segment's outgoing state forward.",
                    },
                ),
                "prompt_format": (
                    list(PROMPT_FORMATS),
                    {
                        "default": PROMPT_FORMATS[0],
                        "tooltip": "T2VA preserves the three fields used by the supplied Studio workflow.",
                    },
                ),
                "active_segment_index": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 31,
                        "step": 1,
                        "tooltip": "Zero-based segment selected by the scalar outputs.",
                    },
                ),
            },
            "optional": {
                "reference_images": (
                    "IMAGE",
                    {
                        "forceInput": True,
                        "tooltip": "Connect H3_Reference_Board.reference_images.",
                    },
                ),
                "reference_manifest": (
                    "STRING",
                    {
                        "forceInput": True,
                        "multiline": True,
                        "default": "",
                        "tooltip": "Connect H3_Reference_Board.reference_manifest.",
                    },
                ),
                "output_language": (
                    ["English", "Chinese"],
                    {"default": "English"},
                ),
                "provider": (
                    providers,
                    {
                        "default": default_provider,
                        "tooltip": "LLM provider used for vision analysis and screenplay generation.",
                    },
                ),
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Legacy per-node API key override.",
                    },
                ),
                "model_name": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Optional per-node model override.",
                    },
                ),
                "temperature": (
                    "FLOAT",
                    {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
                "max_tokens": (
                    "INT",
                    {"default": 4096, "min": 256, "max": 8192, "step": 256},
                ),
            },
        }

    RETURN_TYPES = (
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "FLOAT",
        "STRING",
        "FLOAT",
        "STRING",
        "IMAGE",
        "STRING",
    )
    RETURN_NAMES = (
        "full_story_prompt",
        "story_core",
        "common_description",
        "character_description",
        "location_description",
        "prop_description",
        "style_audio_description",
        "scene_prompts",
        "scene_durations",
        "selected_scene_prompt",
        "selected_scene_duration",
        "scene_plan",
        "selected_scene_reference_images",
        "selected_scene_reference_manifest",
    )
    OUTPUT_IS_LIST = (
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        True,
        True,
        False,
        False,
        False,
        True,
        False,
    )
    FUNCTION = "generate_prompt"
    CATEGORY = "🧪AILab/🎬 MiniMax H3-Promptor"

    def __init__(self, provider_factory=None):
        self.provider_factory = provider_factory or _create_provider

    def generate_prompt(
        self,
        description="",
        total_duration=5.0,
        segment_count=1,
        segment_durations="5",
        segment_briefs="",
        continuity_mode="Continuous",
        prompt_format=PROMPT_FORMATS[0],
        active_segment_index=0,
        reference_images=None,
        reference_manifest="",
        output_language="English",
        provider="",
        api_key="",
        model_name="",
        temperature=0.7,
        max_tokens=4096,
    ):
        """Execute the planner through ComfyUI's list-aware node interface."""

        description = _unwrap_scalar(description, "")
        total_duration = _unwrap_scalar(total_duration, 5.0)
        segment_count = _unwrap_scalar(segment_count, 1)
        segment_durations = _unwrap_scalar(segment_durations, "")
        segment_briefs = _unwrap_scalar(segment_briefs, "")
        continuity_mode = _unwrap_scalar(continuity_mode, "Continuous")
        prompt_format = _unwrap_scalar(prompt_format, PROMPT_FORMATS[0])
        active_segment_index = _unwrap_scalar(active_segment_index, 0)
        reference_manifest = _unwrap_scalar(reference_manifest, "")
        output_language = _unwrap_scalar(output_language, "English")
        provider = _unwrap_scalar(provider, "")
        api_key = _unwrap_scalar(api_key, "")
        model_name = _unwrap_scalar(model_name, "")
        temperature = _unwrap_scalar(temperature, 0.7)
        max_tokens = _unwrap_scalar(max_tokens, 4096)

        if reference_images is None:
            images = []
        elif isinstance(reference_images, list):
            images = reference_images
        else:
            images = [reference_images]

        try:
            config_manager = get_config_manager()
            provider_key = config_manager.find_provider_by_display_name(provider)
            llm = self.provider_factory(
                provider_key,
                config_manager,
                api_key_override=str(api_key or "").strip(),
                model_override=str(model_name or "").strip() or None,
            )
            engine = MultiScenePromptEngine(llm)
            result = engine.generate(
                description=str(description or ""),
                total_duration=total_duration,
                segment_durations=segment_durations,
                segment_briefs=segment_briefs,
                segment_count=int(segment_count),
                reference_images=images,
                reference_manifest=reference_manifest,
                output_language=str(output_language or "English"),
                continuity_mode=str(continuity_mode or "Continuous"),
                prompt_format=str(prompt_format or PROMPT_FORMATS[0]),
                active_segment_index=int(active_segment_index),
                temperature=float(temperature),
                max_tokens=int(max_tokens),
            )
            return (
                result.full_story_prompt,
                result.story_core,
                result.common_description,
                result.character_description,
                result.location_description,
                result.prop_description,
                result.style_audio_description,
                result.scene_prompts,
                result.scene_durations,
                result.selected_scene_prompt,
                result.selected_scene_duration,
                result.scene_plan,
                result.selected_scene_reference_images,
                result.selected_scene_reference_manifest,
            )
        except (MultiSceneGenerationError, ValueError, TypeError) as exc:
            message = f"[H3-MultiScene-Promptor Error] {exc}"
            log_error(message)
            return self._error_outputs(message)
        except Exception as exc:
            message = f"[H3-MultiScene-Promptor Unexpected Error] {exc}"
            log_error(message)
            return self._error_outputs(message)

    @staticmethod
    def _error_outputs(message: str):
        return (
            message,
            "",
            "",
            "",
            "",
            "",
            "",
            [],
            [],
            message,
            0.0,
            json.dumps({"error": message}, ensure_ascii=False),
            [],
            "",
        )


NODE_CLASS_MAPPINGS = {"H3_MultiScene_Promptor": H3_MultiScene_Promptor}
NODE_DISPLAY_NAME_MAPPINGS = {
    "H3_MultiScene_Promptor": "MiniMax H3 Multi-Scene Promptor",
}
