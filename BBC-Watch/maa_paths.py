"""MaaFgo source checkout or installed distribution alongside BBC-Watch."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "assets/resource"
if not RESOURCES.is_dir():
    RESOURCES = ROOT / "resource"
