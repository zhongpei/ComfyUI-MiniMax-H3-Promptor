from __future__ import annotations

import importlib
import unittest

import numpy as np

import tests  # noqa: F401  # Ensures the ComfyUI import shims run under discovery.


manifest_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.reference_manifest"
)
ReferenceManifest = manifest_module.ReferenceManifest

board_module = importlib.import_module(
    "ComfyUI-MiniMax-H3-Promptor.py.reference_board"
)
H3_Reference_Board = board_module.H3_Reference_Board


class ReferenceManifestInterfaceTests(unittest.TestCase):
    def test_builds_stable_picture_tags_with_category_and_scope(self):
        manifest = ReferenceManifest.from_slots(
            [
                {
                    "slot": 2,
                    "image": object(),
                    "category": "character",
                    "name": "Alice",
                    "scope": "all",
                    "note": "red coat",
                },
                {
                    "slot": 7,
                    "image": object(),
                    "category": "location",
                    "name": "Abandoned station",
                    "scope": "segment_2",
                    "note": "wet platform",
                },
            ]
        )

        self.assertEqual(manifest.picture_tags, ["<Picture 1>", "<Picture 2>"])
        self.assertEqual(manifest.entries[0].category, "character")
        self.assertEqual(manifest.entries[1].scope, "segment_2")
        self.assertEqual(
            manifest.to_dict()["references"][0]["name"],
            "Alice",
        )

    def test_normalizes_unknown_categories_without_losing_user_label(self):
        manifest = ReferenceManifest.from_slots(
            [
                {
                    "slot": 1,
                    "image": object(),
                    "category": "not-a-category",
                    "name": "Mystery asset",
                }
            ]
        )

        self.assertEqual(manifest.entries[0].category, "other")
        self.assertEqual(manifest.entries[0].name, "Mystery asset")

    def test_scope_filters_references_per_segment_without_reindexing_tags(self):
        manifest = ReferenceManifest.from_slots(
            [
                {"slot": 1, "image": object(), "category": "character", "name": "Alice", "scope": "all"},
                {"slot": 2, "image": object(), "category": "location", "name": "Station", "scope": "segment_2"},
            ]
        )

        segment_one = manifest.entries_for_segment("segment_1", 0)
        segment_two = manifest.entries_for_segment("segment_2", 1)
        self.assertEqual([entry.picture_tag for entry in segment_one], ["<Picture 1>"])
        self.assertEqual([entry.picture_tag for entry in segment_two], ["<Picture 1>", "<Picture 2>"])

    def test_board_passes_through_batch_images_and_emits_manifest_json(self):
        image_batch = np.zeros((2, 4, 4, 3), dtype=np.float32)
        node = H3_Reference_Board()

        images, manifest_json = node.build_references(
            reference_image_2=image_batch,
            category_2="character",
            name_2="Alice",
            scope_2="segment_1",
            note_2="red coat",
        )

        parsed = ReferenceManifest.from_json(manifest_json)
        self.assertEqual(len(images), 2)
        self.assertEqual(parsed.picture_tags, ["<Picture 1>", "<Picture 2>"])
        self.assertEqual(parsed.entries[0].name, "Alice")
        self.assertEqual(parsed.entries[1].name, "Alice [2]")
        self.assertTrue(H3_Reference_Board.INPUT_IS_LIST)


if __name__ == "__main__":
    unittest.main()
