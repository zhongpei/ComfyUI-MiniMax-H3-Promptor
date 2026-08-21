__version__ = "1.4.0"

from .py.h3_promptor import H3_Promptor
from .py.h3_multi_scene_promptor import H3_MultiScene_Promptor
from .py.reference_board import H3_Reference_Board
from .py.h3_vision_analyzer import H3_Vision_Analyzer as H3_Vision_Analyzer_V2
from .py.h3_vision_analyzer_legacy import H3_Vision_Analyzer_Legacy

NODE_CLASS_MAPPINGS = {
    "H3_Promptor": H3_Promptor,
    "H3_Reference_Board": H3_Reference_Board,
    "H3_MultiScene_Promptor": H3_MultiScene_Promptor,
    # Keep the old node ID stable for existing fixed-port workflows. The
    # upstream v1.3 DOM/API-v3 implementation is exposed explicitly as V2.
    "H3_Vision_Analyzer": H3_Vision_Analyzer_Legacy,
    "H3_Vision_Analyzer_V2": H3_Vision_Analyzer_V2,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "H3_Promptor": "MiniMax H3 Promptor",
    "H3_Reference_Board": "MiniMax H3 Reference Board",
    "H3_MultiScene_Promptor": "MiniMax H3 Multi-Scene Promptor",
    "H3_Vision_Analyzer": "MiniMax H3 Vision Analyzer (Legacy)",
    "H3_Vision_Analyzer_V2": "MiniMax H3 Vision Analyzer",
}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]

# Register backend API routes 
from .py import server_routes

print(
    f"\033[34m[MiniMax-H3-Promptor]\033[0m v\033[93m{__version__}\033[0m | "
    f"\033[93m{len(NODE_CLASS_MAPPINGS)} nodes\033[0m \033[92mLoaded\033[0m"
)
