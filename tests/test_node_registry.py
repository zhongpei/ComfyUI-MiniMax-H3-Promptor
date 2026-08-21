from __future__ import annotations

import importlib
import unittest

import tests  # noqa: F401  # Ensures the ComfyUI import shims run under discovery.


package = importlib.import_module("ComfyUI-MiniMax-H3-Promptor")


class NodeRegistryCompatibilityTests(unittest.TestCase):
    def test_keeps_legacy_nodes_and_registers_two_new_nodes(self):
        mappings = package.NODE_CLASS_MAPPINGS
        self.assertIn("H3_Promptor", mappings)
        self.assertIn("H3_Vision_Analyzer", mappings)
        self.assertIn("H3_Vision_Analyzer_V2", mappings)
        self.assertIn("H3_Reference_Board", mappings)
        self.assertIn("H3_MultiScene_Promptor", mappings)
        self.assertEqual(package.__version__, "1.4.0")


if __name__ == "__main__":
    unittest.main()
