from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import unittest

import numpy as np
import requests
import torch
from PIL import Image

import tests  # noqa: F401  # Ensures the ComfyUI import shims run under discovery.


llama_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.provider_llamacpp"
)
LlamaCppProvider = llama_module.LlamaCppProvider
utils_module = importlib.import_module("ComfyUI-MiniMax-H3-Promptor.py.utils")
MultiScenePromptEngine = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.multi_scene"
).MultiScenePromptEngine
ReferenceManifest = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.reference_manifest"
).ReferenceManifest


RUN_E2E = os.environ.get("H3_RUN_LLAMACPP_E2E") == "1"
DEFAULT_BASE = "http://192.168.2.60:8001/v1"


@unittest.skipUnless(
    RUN_E2E,
    "Set H3_RUN_LLAMACPP_E2E=1 to run tests against a real llama.cpp server.",
)
class LlamaCppMultiSceneEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api_base = os.environ.get("H3_LLAMA_CPP_BASE", DEFAULT_BASE).rstrip("/")
        health_url = cls.api_base[:-3] if cls.api_base.endswith("/v1") else cls.api_base
        health = requests.get(f"{health_url}/health", timeout=10)
        if not health.ok:
            raise unittest.SkipTest(f"llama.cpp health check failed: HTTP {health.status_code}")
        models = requests.get(f"{cls.api_base}/models", timeout=10).json().get("data", [])
        cls.model = os.environ.get("H3_LLAMA_CPP_MODEL") or (models[0].get("id") if models else "local-model")
        cls.provider = LlamaCppProvider(
            api_base=cls.api_base,
            model=cls.model,
            reasoning_budget=int(os.environ.get("H3_LLAMA_CPP_REASONING", "64")),
        )

    def test_real_text_pipeline_generates_multiple_timed_segments(self):
        engine = MultiScenePromptEngine(self.provider)
        result = engine.generate(
            description=(
                "A courier enters a rain-soaked station, notices a red suitcase, "
                "and chooses to carry it toward the last departing train."
            ),
            total_duration=8,
            segment_durations="4,4",
            segment_briefs="The courier enters and notices the suitcase.\nThe courier lifts it and walks toward the train.",
            output_language="English",
            temperature=0.1,
            max_tokens=256,
        )

        plan = json.loads(result.scene_plan)
        self.assertEqual(len(result.scene_prompts), 2)
        self.assertEqual([shot["duration_seconds"] for shot in plan["shots"]], [4.0, 4.0])
        self.assertEqual(plan["total_duration_seconds"], 8.0)
        for prompt in result.scene_prompts:
            self.assertIn("integrated_multimodal_description:", prompt)
            self.assertIn("overall_soundscape:", prompt)
            self.assertIn("non_diegetic_music:", prompt)

    def test_real_server_receives_reference_image_or_reports_missing_mmproj(self):
        tensor = self._reference_tensor()
        encoded = utils_module.tensor_to_base64(tensor, max_frames=1)[0]

        response = self.provider.chat(
            system_prompt="Return JSON with the visible dominant color.",
            user_message="",
            base64_images=[{"text": "Analyze this image."}, {"image": encoded}],
            temperature=0.0,
            max_tokens=32,
        )
        if not response.success and "image input is not supported" in (response.error or "").lower():
            raise unittest.SkipTest(
                "The configured llama.cpp model has no multimodal projector; "
                "start the server with a vision-capable model and --mmproj to enable this check."
            )
        self.assertTrue(response.success, response.error)

    def test_real_multiscene_pipeline_uses_classified_reference_image(self):
        image = self._reference_tensor()
        manifest = ReferenceManifest.from_slots(
            [
                {
                    "slot": 1,
                    "image": image,
                    "category": "style",
                    "name": "Studio visual reference",
                    "scope": "all",
                }
            ]
        )
        engine = MultiScenePromptEngine(self.provider)
        result = engine.generate(
            description="A red suitcase rests in a quiet station while rain falls outside.",
            total_duration=4,
            segment_durations="4",
            segment_briefs="Reveal the suitcase and the rain-soaked station.",
            reference_images=[image],
            reference_manifest=manifest.to_json(),
            output_language="English",
            temperature=0.1,
            max_tokens=256,
        )

        self.assertEqual(len(result.scene_prompts), 1)
        self.assertIn("<Picture 1>", result.scene_prompts[0])
        self.assertIn("<Picture 1>", result.selected_scene_reference_manifest)

    @staticmethod
    def _reference_tensor():
        image_path = Path(__file__).resolve().parents[2] / "example_workflows" / "MiniMax-H3-Promptor.jpg"
        image = Image.open(image_path).convert("RGB").resize((256, 256))
        return torch.from_numpy(np.asarray(image).astype(np.float32) / 255.0)[None]


if __name__ == "__main__":
    unittest.main()
