"""Test package bootstrap for the ComfyUI custom node.

The production package is normally imported by ComfyUI, which provides these
modules.  Unit tests run outside ComfyUI, so the small compatibility shims
below keep the tests focused on the node interfaces under test.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path


# The repository directory contains hyphens, so importlib needs its parent on
# sys.path in order to load the production package as a namespace package.
_CUSTOM_NODES_DIR = Path(__file__).resolve().parents[2]
if str(_CUSTOM_NODES_DIR) not in sys.path:
    sys.path.insert(0, str(_CUSTOM_NODES_DIR))


class _Routes:
    def get(self, _path):
        return lambda function: function

    def post(self, _path):
        return lambda function: function


def _install_comfy_stubs() -> None:
    if "server" not in sys.modules:
        server = types.ModuleType("server")
        server.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=_Routes()))
        sys.modules["server"] = server

    if "folder_paths" not in sys.modules:
        folder_paths = types.ModuleType("folder_paths")
        folder_paths.get_input_directory = lambda: "."
        folder_paths.get_output_directory = lambda: "."
        folder_paths.get_temp_directory = lambda: "."
        sys.modules["folder_paths"] = folder_paths

    if "comfy.model_management" not in sys.modules:
        comfy = sys.modules.setdefault("comfy", types.ModuleType("comfy"))
        model_management = types.ModuleType("comfy.model_management")
        model_management.unload_all_models = lambda: None
        model_management.soft_empty_cache = lambda: None
        sys.modules["comfy.model_management"] = model_management
        comfy.model_management = model_management

    if "comfy_api.latest" not in sys.modules:
        comfy_api = sys.modules.setdefault("comfy_api", types.ModuleType("comfy_api"))
        latest = types.ModuleType("comfy_api.latest")
        latest.io = types.SimpleNamespace(ComfyNode=object, NodeOutput=object)
        sys.modules["comfy_api.latest"] = latest
        comfy_api.latest = latest


_install_comfy_stubs()
