"""Reference-image metadata and ComfyUI transport helpers.

The image tensor and its semantic role are deliberately kept separate.  A
ComfyUI ``IMAGE`` value has no room for metadata, so this module provides a
small manifest seam that gives every connected image a stable H3
``<Picture N>`` tag while preserving the original tensor for downstream
nodes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from typing import Any, Iterable


REFERENCE_CATEGORIES = (
    "character",
    "location",
    "prop",
    "style",
    "other",
)

MAX_REFERENCE_SLOTS = 9


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def normalize_category(value: Any) -> str:
    """Return a supported category without discarding the user's asset name."""

    category = _clean_text(value).lower().replace(" ", "_")
    aliases = {
        "character": "character",
        "角色": "character",
        "person": "character",
        "subject": "character",
        "location": "location",
        "scene": "location",
        "environment": "location",
        "场景": "location",
        "环境": "location",
        "prop": "prop",
        "object": "prop",
        "vehicle": "prop",
        "道具": "prop",
        "style": "style",
        "look": "style",
        "风格": "style",
        "other": "other",
        "其他": "other",
    }
    return aliases.get(category, "other")


def normalize_scope(value: Any) -> str:
    scope = _clean_text(value)
    return scope or "all"


def _single_image_from_batch(image: Any, frame_index: int) -> Any:
    """Return a one-image batch when a ComfyUI IMAGE contains multiple frames."""

    try:
        return image[frame_index : frame_index + 1]
    except Exception:
        try:
            return image[frame_index]
        except Exception:
            return image


def iter_image_frames(image: Any) -> Iterable[tuple[int, Any]]:
    """Yield ``(frame_index, image)`` pairs without importing torch.

    ComfyUI normally supplies an IMAGE tensor shaped ``[B, H, W, C]``.  The
    helper also accepts a single image-like object and ordinary lists, which
    makes the public node interface easy to exercise outside ComfyUI.
    """

    if image is None:
        return

    if isinstance(image, (list, tuple)):
        for item in image:
            yield from iter_image_frames(item)
        return

    shape = getattr(image, "shape", None)
    if shape is not None and len(shape) == 4:
        try:
            batch_size = int(shape[0])
        except (TypeError, ValueError):
            batch_size = 1
        for frame_index in range(max(1, batch_size)):
            yield frame_index, _single_image_from_batch(image, frame_index)
        return

    yield 0, image


@dataclass(frozen=True)
class ReferenceEntry:
    """One image's semantic binding and its H3 picture tag."""

    picture_index: int
    slot: int
    category: str = "other"
    name: str = ""
    scope: str = "all"
    note: str = ""
    frame_index: int = 0

    @property
    def picture_tag(self) -> str:
        return f"<Picture {self.picture_index}>"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["picture_tag"] = self.picture_tag
        return data

    def applies_to(self, segment_id: str, segment_index: int) -> bool:
        """Whether this reference is in scope for a generated segment."""

        scope = self.scope.strip().lower()
        if scope in {"all", "global", "*"}:
            return True

        segment_id_lower = str(segment_id).strip().lower()
        candidates = {
            segment_id_lower,
            str(segment_index + 1),
            f"segment_{segment_index + 1}",
            f"scene_{segment_index + 1}",
        }
        scopes = {
            token.strip().lower()
            for token in scope.replace(";", ",").split(",")
            if token.strip()
        }
        return bool(scopes.intersection(candidates))


class ReferenceManifest:
    """Deep module for image identity, category, scope, and H3 tag mapping."""

    VERSION = 1

    def __init__(self, entries: list[ReferenceEntry] | None = None):
        self.entries = list(entries or [])

    @property
    def picture_tags(self) -> list[str]:
        return [entry.picture_tag for entry in self.entries]

    @property
    def image_count(self) -> int:
        return len(self.entries)

    def entries_for_segment(self, segment_id: str, segment_index: int) -> list[ReferenceEntry]:
        return [
            entry
            for entry in self.entries
            if entry.applies_to(segment_id, segment_index)
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.VERSION,
            "image_count": self.image_count,
            "_media_keys": self.picture_tags,
            "references": [entry.to_dict() for entry in self.entries],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_slots(cls, slots: Iterable[dict[str, Any]]) -> "ReferenceManifest":
        """Build a manifest in slot order while numbering only connected images."""

        normalized_slots = []
        for raw in slots:
            if not isinstance(raw, dict) or raw.get("image") is None:
                continue
            try:
                slot = int(raw.get("slot", 0))
            except (TypeError, ValueError):
                slot = 0
            normalized_slots.append((slot, raw))

        entries: list[ReferenceEntry] = []
        picture_index = 1
        for slot, raw in sorted(normalized_slots, key=lambda item: item[0]):
            for frame_index, _frame in iter_image_frames(raw.get("image")):
                name = _clean_text(raw.get("name"))
                if frame_index and name:
                    name = f"{name} [{frame_index + 1}]"
                entries.append(
                    ReferenceEntry(
                        picture_index=picture_index,
                        slot=slot,
                        category=normalize_category(raw.get("category")),
                        name=name,
                        scope=normalize_scope(raw.get("scope")),
                        note=_clean_text(raw.get("note")),
                        frame_index=frame_index,
                    )
                )
                picture_index += 1
        return cls(entries)

    @classmethod
    def from_json(cls, raw_manifest: str | dict[str, Any] | None) -> "ReferenceManifest":
        if not raw_manifest:
            return cls()
        if isinstance(raw_manifest, str):
            try:
                data = json.loads(raw_manifest)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid reference manifest JSON: {exc}") from exc
        elif isinstance(raw_manifest, dict):
            data = raw_manifest
        else:
            raise ValueError("Reference manifest must be JSON text or a dictionary.")

        raw_entries = data.get("references", data.get("entries", []))
        if not isinstance(raw_entries, list):
            raise ValueError("Reference manifest 'references' must be a list.")

        entries: list[ReferenceEntry] = []
        for fallback_index, raw in enumerate(raw_entries, start=1):
            if not isinstance(raw, dict):
                continue
            try:
                picture_index = int(raw.get("picture_index", fallback_index))
            except (TypeError, ValueError):
                picture_index = fallback_index
            try:
                slot = int(raw.get("slot", picture_index))
            except (TypeError, ValueError):
                slot = picture_index
            try:
                frame_index = int(raw.get("frame_index", 0))
            except (TypeError, ValueError):
                frame_index = 0
            entries.append(
                ReferenceEntry(
                    picture_index=max(1, picture_index),
                    slot=max(1, slot),
                    category=normalize_category(raw.get("category")),
                    name=_clean_text(raw.get("name")),
                    scope=normalize_scope(raw.get("scope")),
                    note=_clean_text(raw.get("note")),
                    frame_index=max(0, frame_index),
                )
            )
        return cls(entries)


def build_reference_slots(
    images: Iterable[Any],
    categories: Iterable[Any] | None = None,
    names: Iterable[Any] | None = None,
    scopes: Iterable[Any] | None = None,
    notes: Iterable[Any] | None = None,
) -> tuple[list[Any], ReferenceManifest]:
    """Flatten board inputs and return images plus their semantic manifest."""

    image_values = list(images or [])
    category_values = list(categories or [])
    name_values = list(names or [])
    scope_values = list(scopes or [])
    note_values = list(notes or [])

    slots: list[dict[str, Any]] = []
    flattened_images: list[Any] = []
    for slot_index, image in enumerate(image_values, start=1):
        if image is None:
            continue
        category = category_values[slot_index - 1] if slot_index <= len(category_values) else "other"
        name = name_values[slot_index - 1] if slot_index <= len(name_values) else ""
        scope = scope_values[slot_index - 1] if slot_index <= len(scope_values) else "all"
        note = note_values[slot_index - 1] if slot_index <= len(note_values) else ""
        slots.append(
            {
                "slot": slot_index,
                "image": image,
                "category": category,
                "name": name,
                "scope": scope,
                "note": note,
            }
        )
        flattened_images.extend(frame for _index, frame in iter_image_frames(image))

    return flattened_images, ReferenceManifest.from_slots(slots)
