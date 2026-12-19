"""MaaFgo source checkout or installed distribution alongside BBC-Watch."""
from pathlib import Path
import _shared

_shared.ensure()
from bbc_shared.paths import find_resource_root

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = find_resource_root(ROOT, prefer_assets=True)
