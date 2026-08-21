"""ComfyUI node for classified reference-image inputs."""

from __future__ import annotations

from .reference_manifest import (
    MAX_REFERENCE_SLOTS,
    REFERENCE_CATEGORIES,
    build_reference_slots,
)


class H3_Reference_Board:
    """Collect standard IMAGE inputs and emit a stable reference manifest."""

    # Accept both ordinary IMAGE tensors and OUTPUT_IS_LIST streams from the
    # existing Vision Analyzer without executing once per image.
    INPUT_IS_LIST = True

    @classmethod
    def INPUT_TYPES(cls):
        optional = {}
        for slot in range(1, MAX_REFERENCE_SLOTS + 1):
            optional[f"reference_image_{slot}"] = (
                "IMAGE",
                {"tooltip": f"Reference image slot {slot}."},
            )
            optional[f"category_{slot}"] = (
                list(REFERENCE_CATEGORIES),
                {
                    "default": "other",
                    "tooltip": "Semantic role used when generating the prompt.",
                },
            )
            optional[f"name_{slot}"] = (
                "STRING",
                {
                    "default": "",
                    "tooltip": "Human-readable identity, location, or asset name.",
                },
            )
            optional[f"scope_{slot}"] = (
                "STRING",
                {
                    "default": "all",
                    "tooltip": "all/global or comma-separated segment IDs, e.g. segment_1,segment_2.",
                },
            )
            optional[f"note_{slot}"] = (
                "STRING",
                {
                    "multiline": True,
                    "default": "",
                    "tooltip": "Extra factual guidance for the vision model.",
                },
            )
        return {"required": {}, "optional": optional}

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("reference_images", "reference_manifest")
    OUTPUT_IS_LIST = (True, False)
    FUNCTION = "build_references"
    CATEGORY = "🧪AILab/🎬 MiniMax H3-Promptor"

    def build_references(self, **kwargs):
        images = [kwargs.get(f"reference_image_{slot}") for slot in range(1, MAX_REFERENCE_SLOTS + 1)]
        categories = [self._widget_value(kwargs.get(f"category_{slot}"), "other") for slot in range(1, MAX_REFERENCE_SLOTS + 1)]
        names = [self._widget_value(kwargs.get(f"name_{slot}"), "") for slot in range(1, MAX_REFERENCE_SLOTS + 1)]
        scopes = [self._widget_value(kwargs.get(f"scope_{slot}"), "all") for slot in range(1, MAX_REFERENCE_SLOTS + 1)]
        notes = [self._widget_value(kwargs.get(f"note_{slot}"), "") for slot in range(1, MAX_REFERENCE_SLOTS + 1)]

        flattened_images, manifest = build_reference_slots(
            images=images,
            categories=categories,
            names=names,
            scopes=scopes,
            notes=notes,
        )
        return flattened_images, manifest.to_json()

    @staticmethod
    def _widget_value(value, default):
        if isinstance(value, list):
            return value[0] if value else default
        return default if value is None else value


NODE_CLASS_MAPPINGS = {"H3_Reference_Board": H3_Reference_Board}
NODE_DISPLAY_NAME_MAPPINGS = {
    "H3_Reference_Board": "MiniMax H3 Reference Board",
}
