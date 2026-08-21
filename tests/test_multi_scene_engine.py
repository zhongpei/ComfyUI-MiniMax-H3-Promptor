from __future__ import annotations

import importlib
import unittest

from types import SimpleNamespace

import tests  # noqa: F401  # Ensures the ComfyUI import shims run under discovery.


multi_scene_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.multi_scene"
)
parse_segment_specs = multi_scene_module.parse_segment_specs
DurationValidationError = multi_scene_module.DurationValidationError
MultiScenePromptEngine = multi_scene_module.MultiScenePromptEngine
PROMPT_FORMATS = multi_scene_module.PROMPT_FORMATS

reference_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.reference_manifest"
)
ReferenceManifest = reference_module.ReferenceManifest

node_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.h3_multi_scene_promptor"
)
H3_MultiScene_Promptor = node_module.H3_MultiScene_Promptor


class FakeLLM:
    model = "fake-model"

    def __init__(self):
        self.calls = []
        self.scene_index = 0

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("base64_images"):
            content = '{"description": "red coat and short black hair"}'
        elif "Build the production bible" in kwargs["user_message"]:
            content = (
                '{"story_core":"Alice finds courage",'
                '"characters":"Alice: red coat, steady gaze",'
                '"locations":"Wet abandoned station",'
                '"props":"Red suitcase",'
                '"visual_style":"Low-key blue light",'
                '"audio_style":"Distant train hum",'
                '"continuity_rules":"Alice and suitcase remain consistent"}'
            )
        else:
            index = self.scene_index + 1
            self.scene_index += 1
            content = (
                '{'
                f'"purpose":"beat {index}",'
                f'"integrated_multimodal_description":"Alice moves through beat {index}",'
                '"overall_soundscape":"footsteps",'
                '"non_diegetic_music":"low pulse",'
                f'"incoming_state":"incoming {index}",'
                f'"outgoing_state":"outgoing {index}",'
                '"references":["<Picture 1>"]'
                '}'
            )
        return SimpleNamespace(success=True, content=content, error=None)


class SegmentPlanningInterfaceTests(unittest.TestCase):
    def test_normalizes_durations_and_assigns_timeline(self):
        specs = parse_segment_specs(
            total_duration=19,
            segment_durations="6,8,5",
            segment_briefs="opening\nchase\nresolution",
        )

        self.assertEqual([spec.id for spec in specs], ["segment_1", "segment_2", "segment_3"])
        self.assertEqual([spec.duration_seconds for spec in specs], [6.0, 8.0, 5.0])
        self.assertEqual((specs[1].start_seconds, specs[1].end_seconds), (6.0, 14.0))
        self.assertEqual(specs[2].brief, "resolution")

    def test_distributes_total_duration_when_briefs_define_segment_count(self):
        specs = parse_segment_specs(
            total_duration=12,
            segment_durations="",
            segment_briefs="first beat\nsecond beat",
        )

        self.assertEqual([spec.duration_seconds for spec in specs], [6.0, 6.0])
        self.assertEqual(specs[-1].end_seconds, 12.0)

    def test_rejects_duration_sum_drift_and_h3_invalid_segment_lengths(self):
        with self.assertRaises(DurationValidationError):
            parse_segment_specs(10, "6,5", "one\ntwo")

        with self.assertRaises(DurationValidationError):
            parse_segment_specs(3, "3", "too short")

    def test_generates_common_bible_segments_and_continuity_with_reference_images(self):
        llm = FakeLLM()
        image = object()
        manifest = ReferenceManifest.from_slots(
            [
                {
                    "slot": 1,
                    "image": image,
                    "category": "character",
                    "name": "Alice",
                }
            ]
        )
        engine = MultiScenePromptEngine(llm, image_encoder=lambda _image: ["encoded"])

        result = engine.generate(
            description="Alice enters the abandoned station and finds a suitcase.",
            total_duration=8,
            segment_durations="4,4",
            segment_briefs="arrival\nfinds suitcase",
            reference_images=[image],
            reference_manifest=manifest.to_json(),
            output_language="English",
        )

        self.assertEqual(len(result.scene_prompts), 2)
        self.assertIn("Characters:", result.common_description)
        self.assertIn("<Picture 1>", result.scene_prompts[0])
        self.assertIn("integrated_multimodal_description:", result.scene_prompts[1])
        plan = __import__("json").loads(result.scene_plan)
        self.assertEqual([shot["duration_seconds"] for shot in plan["shots"]], [4.0, 4.0])
        self.assertEqual(plan["shots"][1]["incoming_state"], "incoming 2")
        self.assertEqual(len(llm.calls), 4)  # one vision call, one bible, two segments
        self.assertEqual(
            llm.calls[-1]["user_message"].split("INCOMING STATE:\n", 1)[1].split("\n\n", 1)[0],
            "outgoing 1",
        )

    def test_comfy_node_exposes_list_and_scalar_outputs_for_active_segment(self):
        import torch

        llm = FakeLLM()
        node = H3_MultiScene_Promptor(
            provider_factory=lambda *_args, **_kwargs: llm,
        )
        image = torch.zeros((1, 4, 4, 3), dtype=torch.float32)
        manifest = ReferenceManifest.from_slots(
            [{"slot": 1, "image": image, "category": "character", "name": "Alice"}]
        )

        outputs = node.generate_prompt(
            description="Alice crosses the station.",
            total_duration=8,
            segment_durations="4,4",
            segment_briefs="arrival\nexit",
            active_segment_index=1,
            reference_images=[image],
            reference_manifest=manifest.to_json(),
        )

        self.assertEqual(len(outputs), 14)
        self.assertEqual(len(outputs[7]), 2)
        self.assertEqual(outputs[10], 4.0)
        self.assertIn("beat 2", outputs[9])
        self.assertEqual(len(outputs[12]), 1)

    def test_ref2va_format_adds_official_subject_bindings_for_character_references(self):
        llm = FakeLLM()
        image = object()
        manifest = ReferenceManifest.from_slots(
            [{"slot": 1, "image": image, "category": "character", "name": "Alice"}]
        )
        result = MultiScenePromptEngine(
            llm,
            image_encoder=lambda _image: ["encoded"],
        ).generate(
            description="Alice waits by the platform.",
            total_duration=4,
            segment_durations="4",
            reference_images=[image],
            reference_manifest=manifest.to_json(),
            prompt_format=PROMPT_FORMATS[1],
        )

        self.assertIn("subject_definitions:", result.selected_scene_prompt)
        self.assertIn("<Subject 1>", result.selected_scene_prompt)


if __name__ == "__main__":
    unittest.main()
