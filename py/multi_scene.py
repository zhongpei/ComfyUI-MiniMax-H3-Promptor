"""Multi-segment screenplay planning and H3 prompt generation.

The public seam is intentionally small: callers provide a story brief,
durations, optional classified reference images, and an LLM adapter.  The
implementation hides duration validation, reference selection, staged
generation, continuity state, and H3-compatible prompt assembly behind that
interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import re
from typing import Any, Callable, Iterable

from .post_processor import PostProcessor
from .reference_manifest import ReferenceEntry, ReferenceManifest, iter_image_frames
from .response_parser import ResponseParser
from .utils import tensor_to_base64


MIN_SEGMENT_SECONDS = 4.0
MAX_SEGMENT_SECONDS = 15.0
DURATION_TOLERANCE = 0.01

CONTINUITY_MODES = ("Continuous", "Independent")
PROMPT_FORMATS = ("T2VA (3 sections)", "Ref2VA (full reference sections)")


class DurationValidationError(ValueError):
    """Raised when a segment timeline cannot be rendered by the current H3 node."""


class MultiSceneGenerationError(RuntimeError):
    """Raised when a staged LLM request cannot produce a usable result."""


def _as_text(value: Any) -> str:
    return str(value or "").strip()


def _float_value(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DurationValidationError(f"{label} must be a number.") from exc
    if not math.isfinite(number):
        raise DurationValidationError(f"{label} must be finite.")
    return number


def _parse_duration_values(value: Any) -> list[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return []
    if isinstance(value, str):
        raw = value.strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = [item for item in re.split(r"[,;\n]+", raw) if item.strip()]
    else:
        parsed = value
    if not isinstance(parsed, (list, tuple)):
        parsed = [parsed]
    return [_float_value(item, "segment duration") for item in parsed]


def _parse_briefs(value: Any) -> list[tuple[str | None, str]]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return []
    if isinstance(value, str):
        raw = value.strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = [line.strip() for line in raw.splitlines() if line.strip()]
    else:
        parsed = value
    if not isinstance(parsed, (list, tuple)):
        parsed = [parsed]

    result: list[tuple[str | None, str]] = []
    for item in parsed:
        if isinstance(item, dict):
            segment_id = _as_text(item.get("id")) or None
            brief = _as_text(item.get("brief", item.get("description", "")))
        else:
            line = _as_text(item)
            segment_id = None
            brief = line
            if "|" in line:
                maybe_id, maybe_brief = line.split("|", 1)
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", maybe_id.strip()):
                    segment_id = maybe_id.strip()
                    brief = maybe_brief.strip()
        result.append((segment_id, brief))
    return result


@dataclass(frozen=True)
class SegmentSpec:
    id: str
    index: int
    duration_seconds: float
    start_seconds: float
    end_seconds: float
    brief: str = ""


def parse_segment_specs(
    total_duration: Any,
    segment_durations: Any = "",
    segment_briefs: Any = "",
    segment_count: int = 1,
) -> list[SegmentSpec]:
    """Normalize user timing inputs into an exact, renderable timeline."""

    durations = _parse_duration_values(segment_durations)
    briefs = _parse_briefs(segment_briefs)
    try:
        requested_count = max(1, int(segment_count or 1))
    except (TypeError, ValueError) as exc:
        raise DurationValidationError("segment_count must be a positive integer.") from exc

    if durations:
        count = len(durations)
    elif briefs:
        count = len(briefs)
    else:
        count = requested_count

    if briefs and durations and len(briefs) > len(durations):
        raise DurationValidationError(
            "segment_briefs contains more entries than segment_durations."
        )

    total = _float_value(total_duration, "total_duration") if total_duration not in (None, "") else 0.0
    if total <= 0 and durations:
        total = sum(durations)
    if total <= 0:
        raise DurationValidationError("total_duration must be greater than zero.")

    if not durations:
        each = total / count
        durations = [each] * count

    for index, duration in enumerate(durations, start=1):
        if duration < MIN_SEGMENT_SECONDS or duration > MAX_SEGMENT_SECONDS:
            raise DurationValidationError(
                f"segment {index} duration must be between "
                f"{MIN_SEGMENT_SECONDS:g} and {MAX_SEGMENT_SECONDS:g} seconds; got {duration:g}."
            )

    duration_sum = sum(durations)
    if not math.isclose(duration_sum, total, abs_tol=DURATION_TOLERANCE):
        raise DurationValidationError(
            f"segment durations sum to {duration_sum:g}s, but total_duration is {total:g}s."
        )

    specs: list[SegmentSpec] = []
    cursor = 0.0
    for index, duration in enumerate(durations):
        supplied_id, brief = briefs[index] if index < len(briefs) else (None, "")
        segment_id = supplied_id or f"segment_{index + 1}"
        start = round(cursor, 6)
        cursor = round(cursor + duration, 6)
        specs.append(
            SegmentSpec(
                id=segment_id,
                index=index,
                duration_seconds=float(duration),
                start_seconds=start,
                end_seconds=cursor,
                brief=brief,
            )
        )
    return specs


def _unwrap_scalar(value: Any, default: Any = "") -> Any:
    """Unwrap the one-item lists passed by ComfyUI INPUT_IS_LIST nodes."""

    if isinstance(value, list):
        if not value:
            return default
        if len(value) == 1:
            return value[0]
    if value is None:
        return default
    return value


def _json_object(content: str) -> dict[str, Any] | None:
    parsed = ResponseParser.extract_json_content(content or "")
    return parsed if isinstance(parsed, dict) else None


def _field(data: dict[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        value = data.get(key)
        if value is not None and _as_text(value):
            return _as_text(value)
    return default


def _format_section(title: str, value: str) -> str:
    return f"{title}:\n{value.strip() if value.strip() else 'N/A'}"


@dataclass
class MultiSceneResult:
    full_story_prompt: str
    story_core: str
    common_description: str
    character_description: str
    location_description: str
    prop_description: str
    style_audio_description: str
    scene_prompts: list[str]
    scene_durations: list[float]
    scene_plan: str
    selected_scene_prompt: str
    selected_scene_duration: float
    selected_scene_reference_images: list[Any] = field(default_factory=list)
    selected_scene_reference_manifest: str = ""


class MultiScenePromptEngine:
    """Deep module behind the ComfyUI multi-scene Promptor node."""

    def __init__(
        self,
        llm: Any,
        image_encoder: Callable[[Any], list[str]] | None = None,
    ):
        self.llm = llm
        self.image_encoder = image_encoder or tensor_to_base64

    def generate(
        self,
        *,
        description: str,
        total_duration: Any,
        segment_durations: Any = "",
        segment_briefs: Any = "",
        segment_count: int = 1,
        reference_images: Iterable[Any] | None = None,
        reference_manifest: str | dict[str, Any] | None = None,
        output_language: str = "English",
        continuity_mode: str = "Continuous",
        prompt_format: str = PROMPT_FORMATS[0],
        active_segment_index: int = 0,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> MultiSceneResult:
        specs = parse_segment_specs(
            total_duration=total_duration,
            segment_durations=segment_durations,
            segment_briefs=segment_briefs,
            segment_count=segment_count,
        )
        continuity = continuity_mode if continuity_mode in CONTINUITY_MODES else "Continuous"
        format_name = prompt_format if prompt_format in PROMPT_FORMATS else PROMPT_FORMATS[0]
        images, manifest = self._normalize_references(reference_images, reference_manifest)

        profiles = self._analyze_references(
            images=images,
            manifest=manifest,
            output_language=output_language,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        bible = self._generate_bible(
            description=description,
            specs=specs,
            profiles=profiles,
            output_language=output_language,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        scene_prompts: list[str] = []
        scene_durations = [spec.duration_seconds for spec in specs]
        shots: list[dict[str, Any]] = []
        previous_state = "No incoming state; establish the first visible state clearly."
        scene_reference_indexes: list[list[int]] = []

        for spec in specs:
            scoped_entries = manifest.entries_for_segment(spec.id, spec.index)
            scoped_profiles = [
                profile
                for profile in profiles
                if profile["picture_index"] in {entry.picture_index for entry in scoped_entries}
            ]
            scene_data = self._generate_scene(
                description=description,
                spec=spec,
                bible=bible,
                profiles=scoped_profiles,
                previous_state=previous_state,
                continuity_mode=continuity,
                output_language=output_language,
                temperature=temperature,
                max_tokens=max_tokens,
            )

            selected_entries = self._select_scene_references(
                manifest=manifest,
                scoped_entries=scoped_entries,
                scene_data=scene_data,
            )
            selected_tags = [entry.picture_tag for entry in selected_entries]
            body = _field(
                scene_data,
                "integrated_multimodal_description",
                "detailed_description",
                "description",
                default="Describe the requested cinematic action clearly.",
            )
            anchors = self._reference_anchor_text(selected_entries, profiles)
            if anchors and not any(entry.picture_tag in body for entry in selected_entries):
                body = f"{anchors}\n{body}"

            soundscape = _field(
                scene_data,
                "overall_soundscape",
                "soundscape",
                "audio",
                default="Ambient environmental sound matching the visible action.",
            )
            music = _field(
                scene_data,
                "non_diegetic_music",
                "music",
                "score",
                default="N/A",
            )
            raw_prompt = "\n\n".join(
                (
                    _format_section("integrated_multimodal_description", f"[Shot 1] {body}"),
                    _format_section("overall_soundscape", soundscape),
                    _format_section("non_diegetic_music", music),
                )
            )
            task_type = "Ref2VA" if format_name.startswith("Ref2VA") else "T2V"
            subject_definitions = (
                self._subject_definitions(selected_entries, profiles)
                if task_type == "Ref2VA"
                else ""
            )
            compiled_prompt = PostProcessor.clean(
                raw_prompt,
                task_type=task_type,
                subject_defs=subject_definitions,
                duration=spec.duration_seconds,
            )
            scene_prompts.append(compiled_prompt)

            outgoing_state = _field(
                scene_data,
                "outgoing_state",
                "end_state",
                default=(
                    "Preserve the last visible pose, camera, lighting, environment, "
                    "props, and audio state into the next segment."
                ),
            )
            incoming_state = _field(
                scene_data,
                "incoming_state",
                "start_state",
                default=previous_state,
            )
            shots.append(
                {
                    "id": spec.id,
                    "index": spec.index,
                    "start_seconds": spec.start_seconds,
                    "end_seconds": spec.end_seconds,
                    "duration_seconds": spec.duration_seconds,
                    "brief": spec.brief,
                    "references": selected_tags,
                    "incoming_state": incoming_state,
                    "outgoing_state": outgoing_state,
                    "prompt": [
                        _format_section("integrated_multimodal_description", f"[Shot 1] {body}"),
                        _format_section("overall_soundscape", soundscape),
                        _format_section("non_diegetic_music", music),
                    ],
                    "prompt_text": compiled_prompt,
                }
            )
            scene_reference_indexes.append([entry.picture_index for entry in selected_entries])
            previous_state = outgoing_state

        plan = {
            "version": 1,
            "total_duration_seconds": round(sum(scene_durations), 6),
            "continuity_mode": continuity,
            "prompt_format": format_name,
            "references": profiles,
            "shots": shots,
        }
        scene_plan = json.dumps(plan, ensure_ascii=False, indent=2)

        common_description = self._bible_as_text(bible)
        category_descriptions = {
            "characters": _field(bible, "characters", "character_bible"),
            "locations": _field(bible, "locations", "location_bible", "environments"),
            "props": _field(bible, "props", "prop_bible", "assets"),
            "style_audio": "\n\n".join(
                filter(
                    None,
                    (
                        _field(bible, "visual_style", "style", "cinematography"),
                        _field(bible, "audio_style", "audio", "sound_style"),
                        _field(bible, "continuity_rules", "continuity"),
                    ),
                )
            ),
        }
        full_story = self._full_story_text(
            description=description,
            story_core=_field(bible, "story_core", "logline", "theme"),
            common_description=common_description,
            shots=shots,
        )
        selected_index = min(
            max(self._coerce_index(active_segment_index), 0),
            len(scene_prompts) - 1,
        )
        selected_entries = [
            manifest.entries[index - 1]
            for index in scene_reference_indexes[selected_index]
            if 0 < index <= len(manifest.entries)
        ]
        selected_images = [
            images[index - 1]
            for index in scene_reference_indexes[selected_index]
            if 0 < index <= len(images)
        ]

        return MultiSceneResult(
            full_story_prompt=full_story,
            story_core=_field(bible, "story_core", "logline", "theme"),
            common_description=common_description,
            character_description=category_descriptions["characters"],
            location_description=category_descriptions["locations"],
            prop_description=category_descriptions["props"],
            style_audio_description=category_descriptions["style_audio"],
            scene_prompts=scene_prompts,
            scene_durations=scene_durations,
            scene_plan=scene_plan,
            selected_scene_prompt=scene_prompts[selected_index],
            selected_scene_duration=scene_durations[selected_index],
            selected_scene_reference_images=selected_images,
            selected_scene_reference_manifest=ReferenceManifest(selected_entries).to_json(),
        )

    def _coerce_index(self, value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _normalize_references(
        reference_images: Iterable[Any] | None,
        raw_manifest: str | dict[str, Any] | None,
    ) -> tuple[list[Any], ReferenceManifest]:
        images: list[Any] = []
        for image in reference_images or []:
            images.extend(frame for _index, frame in iter_image_frames(image))
        manifest = ReferenceManifest.from_json(raw_manifest)
        if not manifest.entries and images:
            manifest = ReferenceManifest.from_slots(
                [
                    {
                        "slot": index,
                        "image": image,
                        "category": "other",
                        "name": f"Reference {index}",
                    }
                    for index, image in enumerate(images, start=1)
                ]
            )
        if len(manifest.entries) != len(images):
            if not images and manifest.entries:
                return images, manifest
            raise MultiSceneGenerationError(
                "reference_images and reference_manifest contain different numbers of images."
            )
        return images, manifest

    def _chat(
        self,
        *,
        system_prompt: str,
        user_message: str,
        base64_images: list[dict[str, str]] | None,
        temperature: float,
        max_tokens: int,
    ):
        response = self.llm.chat(
            system_prompt=system_prompt,
            user_message=user_message,
            base64_images=base64_images,
            temperature=temperature,
            max_tokens=max_tokens,
            model=getattr(self.llm, "model", None),
        )
        if not getattr(response, "success", False):
            raise MultiSceneGenerationError(getattr(response, "error", "LLM request failed."))
        return response

    def _analyze_references(
        self,
        *,
        images: list[Any],
        manifest: ReferenceManifest,
        output_language: str,
        temperature: float,
        max_tokens: int,
    ) -> list[dict[str, Any]]:
        profiles: list[dict[str, Any]] = []
        for entry, image in zip(manifest.entries, images):
            category_instruction = {
                "character": "identity, face, hair, body, wardrobe, expression, and stable visual traits",
                "location": "layout, architecture, spatial anchors, time, weather, lighting, and camera geography",
                "prop": "shape, material, markings, scale, function, and continuity state",
                "style": "palette, contrast, lens language, composition, texture, and motion style",
                "other": "all visible factual details relevant to using this image as a reference",
            }[entry.category]
            prompt = (
                "Analyze the attached reference image for a multi-segment video production. "
                f"It is classified as {entry.category!r} and named {entry.name or entry.picture_tag!r}. "
                f"Describe only {category_instruction}. Do not invent biography or hidden facts. "
                f"Return JSON: {{\"description\": \"...\"}}. Write in {output_language}.\n"
                f"User note: {entry.note or 'none'}"
            )
            encoded = self.image_encoder(image)
            payload: list[dict[str, str]] = [{"text": prompt}]
            payload.extend({"image": image_data} for image_data in encoded)
            response = self._chat(
                system_prompt="You are a factual visual reference analyst. Return compact JSON only.",
                user_message="",
                base64_images=payload,
                temperature=min(temperature, 0.3),
                max_tokens=min(max_tokens, 1024),
            )
            parsed = _json_object(response.content) or {}
            description = _field(parsed, "description", "analysis", "details", default=response.content.strip())
            profiles.append(
                {
                    "picture_tag": entry.picture_tag,
                    "picture_index": entry.picture_index,
                    "slot": entry.slot,
                    "category": entry.category,
                    "name": entry.name,
                    "scope": entry.scope,
                    "note": entry.note,
                    "description": description,
                }
            )
        return profiles

    def _generate_bible(
        self,
        *,
        description: str,
        specs: list[SegmentSpec],
        profiles: list[dict[str, Any]],
        output_language: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        schema = (
            "story_core, characters, locations, props, visual_style, audio_style, "
            "continuity_rules"
        )
        user_message = (
            "Build the production bible for a multi-segment video. Generate the common facts once; "
            "do not put segment-specific action into the common bible. Return JSON with exactly these "
            f"top-level keys: {schema}. Write in {output_language}.\n\n"
            f"STORY BRIEF:\n{description.strip()}\n\n"
            "SEGMENT TIMELINE:\n"
            + "\n".join(
                f"- {spec.id}: {spec.duration_seconds:g}s, brief={spec.brief or 'derive from story brief'}"
                for spec in specs
            )
            + "\n\nREFERENCE PROFILES:\n"
            + json.dumps(profiles, ensure_ascii=False, indent=2)
        )
        response = self._chat(
            system_prompt=(
                "You are a screenplay developer and visual bible editor. "
                "Separate stable production facts from per-segment events. Return valid JSON only."
            ),
            user_message=user_message,
            base64_images=None,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        parsed = _json_object(response.content)
        if parsed is not None:
            return parsed
        return {
            "story_core": "",
            "characters": "",
            "locations": "",
            "props": "",
            "visual_style": "",
            "audio_style": "",
            "continuity_rules": "",
            "common_description": response.content.strip(),
        }

    def _generate_scene(
        self,
        *,
        description: str,
        spec: SegmentSpec,
        bible: dict[str, Any],
        profiles: list[dict[str, Any]],
        previous_state: str,
        continuity_mode: str,
        output_language: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        continuity_instruction = (
            "This is a continuous segment. Preserve incoming pose/action phase, camera, lighting, "
            "environment, prop state, ambience, and speaker identity unless the brief explicitly changes them."
            if continuity_mode == "Continuous"
            else "This is an independent segment. Establish its own opening state, while respecting the common bible."
        )
        user_message = (
            "Generate one render-ready segment as JSON. Do not rewrite the entire production bible. "
            "Return keys: purpose, participants, action, camera, dialogue, integrated_multimodal_description, "
            "overall_soundscape, non_diegetic_music, references, incoming_state, outgoing_state. "
            f"Write in {output_language}. Target duration is exactly {spec.duration_seconds:g} seconds.\n\n"
            f"STORY BRIEF:\n{description.strip()}\n\n"
            f"COMMON BIBLE:\n{json.dumps(bible, ensure_ascii=False, indent=2)}\n\n"
            f"SEGMENT ID: {spec.id}\nSEGMENT BRIEF: {spec.brief or 'derive the next dramatic beat'}\n"
            f"INCOMING STATE:\n{previous_state}\n\n{continuity_instruction}\n\n"
            f"IN-SCOPE REFERENCES:\n{json.dumps(profiles, ensure_ascii=False, indent=2)}"
        )
        response = self._chat(
            system_prompt=(
                "You are a film director writing a precise H3 video segment. "
                "Return valid JSON only and keep actions physically continuous."
            ),
            user_message=user_message,
            base64_images=None,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        parsed = _json_object(response.content)
        if parsed is not None:
            return parsed
        return {
            "integrated_multimodal_description": response.content.strip(),
            "overall_soundscape": "Ambient environmental sound matching the action.",
            "non_diegetic_music": "N/A",
            "incoming_state": previous_state,
            "outgoing_state": "Preserve the final visible state into the next segment.",
        }

    @staticmethod
    def _select_scene_references(
        *,
        manifest: ReferenceManifest,
        scoped_entries: list[ReferenceEntry],
        scene_data: dict[str, Any],
    ) -> list[ReferenceEntry]:
        requested = scene_data.get("references", scene_data.get("reference_tags", []))
        if isinstance(requested, str):
            requested = [requested]
        if not isinstance(requested, list) or not requested:
            return scoped_entries
        requested_text = {str(item).strip().lower() for item in requested}
        selected = [
            entry
            for entry in scoped_entries
            if entry.picture_tag.lower() in requested_text
            or entry.name.lower() in requested_text
            or str(entry.picture_index) in requested_text
        ]
        return selected or scoped_entries

    @staticmethod
    def _reference_anchor_text(
        entries: list[ReferenceEntry],
        profiles: list[dict[str, Any]],
    ) -> str:
        profile_by_index = {profile["picture_index"]: profile for profile in profiles}
        lines = []
        for entry in entries:
            profile = profile_by_index.get(entry.picture_index, {})
            label = entry.name or entry.category
            description = profile.get("description") or entry.note or "visual reference"
            lines.append(
                f"{entry.picture_tag} is the {entry.category} reference for {label}: {description}."
            )
        return "\n".join(lines)

    @staticmethod
    def _subject_definitions(
        entries: list[ReferenceEntry],
        profiles: list[dict[str, Any]],
    ) -> str:
        """Build official Subject bindings only for full-reference output mode."""

        profile_by_index = {profile["picture_index"]: profile for profile in profiles}
        lines = []
        subject_index = 1
        for entry in entries:
            if entry.category not in {"character", "prop"}:
                continue
            profile = profile_by_index.get(entry.picture_index, {})
            label = entry.name or entry.category
            description = profile.get("description") or entry.note or "stable visual traits"
            lines.append(
                f"<Subject {subject_index}> is the {label} in {entry.picture_tag}, "
                f"with {description.rstrip('.')}."
            )
            subject_index += 1
        return "\n".join(lines)

    @staticmethod
    def _bible_as_text(bible: dict[str, Any]) -> str:
        sections = (
            ("story_core", "Story core"),
            ("characters", "Characters"),
            ("locations", "Locations"),
            ("props", "Props"),
            ("visual_style", "Visual style"),
            ("audio_style", "Audio style"),
            ("continuity_rules", "Continuity rules"),
        )
        return "\n\n".join(
            f"{title}:\n{_as_text(bible.get(key))}"
            for key, title in sections
            if _as_text(bible.get(key))
        ) or _as_text(bible.get("common_description"))

    @staticmethod
    def _full_story_text(
        *,
        description: str,
        story_core: str,
        common_description: str,
        shots: list[dict[str, Any]],
    ) -> str:
        parts = [
            "[STORY BRIEF]",
            description.strip(),
            "[STORY CORE]",
            story_core or "N/A",
            "[COMMON PRODUCTION BIBLE]",
            common_description or "N/A",
        ]
        for shot in shots:
            parts.extend(
                (
                    f"[SEGMENT {shot['index'] + 1}: {shot['id']}]",
                    f"Duration: {shot['duration_seconds']:g}s "
                    f"({shot['start_seconds']:g}-{shot['end_seconds']:g}s)",
                    shot["prompt_text"],
                )
            )
        return "\n\n".join(parts).strip()
