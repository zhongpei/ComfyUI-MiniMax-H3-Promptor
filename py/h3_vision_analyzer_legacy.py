"""Compatibility Vision Analyzer for pre-v1.3 ComfyUI workflows."""

from __future__ import annotations

import json
from pathlib import Path

from .config_manager import get_config_manager
from .utils import _create_provider, log_error, log_info, tensor_to_base64


PRESETS_FILE = Path(__file__).parent.parent / "vision_prompts.json"

DEFAULT_PRESETS = {
    "image_prompts": {
        "Subject / Identity": "Focus exclusively on describing the main subject's appearance, facial features, and clothing.",
        "Comprehensive": "Analyze the entire image in extreme detail (subjects, environment, lighting, composition, mood).",
        "Action / Emotion": "Analyze only the physical actions, body language, posture, and facial expressions of the subject.",
        "Face & Expression Focus": "Analyze the facial features, gaze, and micro-expressions intimately.",
        "Prop & Object Interaction": "Focus purely on what objects the subject is holding or interacting with, and how they interact.",
        "Lighting & Camera": "Describe only the camera angle/framing and the ambient lighting setup.",
        "Cinematic Composition": "Analyze framing techniques, depth of field, foreground/background separation, and lens characteristics.",
        "Style & Aesthetics": "Focus solely on the artistic style, color palette, texture, and overall mood.",
        "Color Palette & Texture": "Focus exclusively on the dominating colors, contrast ratios, and visual textures present.",
    },
    "video_prompts": {
        "Motion Focus": "Focus strictly on the choreography, speed, and physical movement executed by the subject.",
        "Comprehensive": "Analyze the sequential pacing, camera movement, and subject motion across all provided keyframes.",
        "Camera Tracking": "Focus entirely on tracking how the virtual camera moves.",
        "Temporal Flow": "Analyze the overall pacing, transitions, and scene progression across the extracted frames.",
        "Physics & Momentum": "Analyze the realistic physics, gravity, weight, and momentum of the moving subjects or objects.",
        "Background Dynamics": "Focus exclusively on what is moving in the environment or background.",
    },
}


def _load_presets() -> dict:
    try:
        with open(PRESETS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        log_error(f"Failed to load legacy vision presets: {exc}")
        return DEFAULT_PRESETS


PRESETS = _load_presets()
IMAGE_MODES = list(PRESETS.get("image_prompts", DEFAULT_PRESETS["image_prompts"]).keys())
VIDEO_MODES = list(PRESETS.get("video_prompts", DEFAULT_PRESETS["video_prompts"]).keys())


def _provider_choices() -> tuple[list[str], str]:
    """Build legacy-node choices from the v1.3 Settings Hub config."""
    fallback = ["openai", "ollama", "llamacpp", "gemini", "claude"]
    try:
        config = get_config_manager().load()
        providers = config.get("providers", {})
        default_key = config.get("defaults", {}).get("vision_provider")
        choices = []
        default_choice = ""
        for key, provider in providers.items():
            if provider.get("enabled", True) is False:
                continue
            name = str(provider.get("name", key))
            model = str(provider.get("model", ""))
            label = f"{name} ({model})" if model else name
            if label not in choices:
                choices.append(label)
            # Keep the pre-v1.3 short names in the combo so saved old
            # workflows remain valid and resolve through ConfigManager.
            if name not in choices:
                choices.append(name)
            if key == default_key:
                default_choice = label
        choices = sorted(choices, key=str.lower) or fallback
        return choices, default_choice if default_choice in choices else choices[0]
    except Exception:
        return fallback, fallback[0]


class H3_Vision_Analyzer_Legacy:
    """The original fixed-port Vision Analyzer kept for old workflows."""

    @classmethod
    def INPUT_TYPES(cls):
        provider_choices, default_provider = _provider_choices()
        return {
            "required": {},
            "optional": {
                "image_ref_1": ("IMAGE", {}),
                "mode_1": (IMAGE_MODES, {"default": IMAGE_MODES[0]}),
                "image_ref_2": ("IMAGE", {}),
                "mode_2": (IMAGE_MODES, {"default": IMAGE_MODES[0]}),
                "image_ref_3": ("IMAGE", {}),
                "mode_3": (IMAGE_MODES, {"default": IMAGE_MODES[0]}),
                "image_ref_4": ("IMAGE", {}),
                "mode_4": (IMAGE_MODES, {"default": IMAGE_MODES[0]}),
                "video_ref": ("IMAGE", {"tooltip": "Video batch input."}),
                "mode_video": (VIDEO_MODES, {"default": VIDEO_MODES[0]}),
                "output_language": (
                    ["English", "Chinese"],
                    {"default": "English", "tooltip": "Language for the analysis output."},
                ),
                "provider": (
                    provider_choices,
                    {"default": default_provider, "tooltip": "Vision LLM provider."},
                ),
                "api_key": ("STRING", {"default": "", "tooltip": "Legacy API key override."}),
                "model_name": ("STRING", {"default": "", "tooltip": "Legacy model override."}),
                "temperature": ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05}),
                "max_tokens": ("INT", {"default": 2048, "min": 256, "max": 8192, "step": 256}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("vision_context",)
    FUNCTION = "analyze_media"
    CATEGORY = "🧪AILab/🎬 MiniMax H3-Promptor"

    @staticmethod
    def _prompt(mode: str, is_video: bool = False) -> str:
        group = "video_prompts" if is_video else "image_prompts"
        return PRESETS.get(group, {}).get(mode, "Analyze visually.")

    def analyze_media(
        self,
        image_ref_1=None,
        mode_1: str = IMAGE_MODES[0],
        image_ref_2=None,
        mode_2: str = IMAGE_MODES[0],
        image_ref_3=None,
        mode_3: str = IMAGE_MODES[0],
        image_ref_4=None,
        mode_4: str = IMAGE_MODES[0],
        video_ref=None,
        mode_video: str = VIDEO_MODES[0],
        output_language: str = "English",
        provider: str = "openai",
        api_key: str = "",
        model_name: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ):
        try:
            images = []
            instructions = []
            media_tags = []
            refs = [
                (image_ref_1, mode_1),
                (image_ref_2, mode_2),
                (image_ref_3, mode_3),
                (image_ref_4, mode_4),
            ]

            for index, (image, mode) in enumerate(refs, start=1):
                if image is None:
                    continue
                media_tags.append(f"IMG{index}")
                images.extend(tensor_to_base64(image, max_frames=1))
                instructions.append(
                    f"Regarding [Image {index}]: {self._prompt(mode)}"
                )

            if video_ref is not None:
                media_tags.append("VID")
                frames = tensor_to_base64(video_ref, max_frames=4)
                images.extend(frames)
                instructions.append(
                    f"Regarding [Video] ({len(frames)} extracted keyframes): "
                    f"{self._prompt(mode_video, is_video=True)}"
                )

            if not images:
                return ("No visual media provided for analysis.",)

            language = (
                " You MUST write your entire analysis in Simplified Chinese (简体中文)."
                if output_language.lower() == "chinese"
                else ""
            )
            system_prompt = (
                "You are an expert film director and visual analyst. "
                "Analyze the provided visual media precisely according to the "
                "specific instruction for each item. Focus strictly on visual "
                f"aspects.{language}"
            )
            user_message = (
                "Please analyze the provided visuals based on these instructions:\n\n"
                + "\n".join(instructions)
            )

            config_manager = get_config_manager()
            provider_key = config_manager.find_provider_by_display_name(provider)
            llm = _create_provider(
                provider_key,
                config_manager,
                api_key_override=api_key.strip(),
                model_override=model_name.strip() or None,
            )
            log_info(f"Legacy analyzer calling {provider_key} with {len(images)} frames...")

            response = llm.chat(
                system_prompt=system_prompt,
                user_message=user_message,
                base64_images=images,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            if not response.success:
                log_error(response.error)
                return (f"[Vision Analyzer Error]: {response.error}",)

            signature = " ".join(media_tags)
            return (f"[MEDIA_SIGNATURE: {signature}]\n{response.content.strip()}",)
        except Exception as exc:
            log_error(str(exc))
            return (f"[Analyzer Exception]: {exc}",)


NODE_CLASS_MAPPINGS = {"H3_Vision_Analyzer": H3_Vision_Analyzer_Legacy}
NODE_DISPLAY_NAME_MAPPINGS = {"H3_Vision_Analyzer": "MiniMax H3 Vision Analyzer (Legacy)"}
