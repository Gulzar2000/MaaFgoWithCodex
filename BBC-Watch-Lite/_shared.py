"""Locate sibling bbc_shared from source checkouts; no-op in bundled/frozen builds."""
from pathlib import Path
import sys


def ensure():
    if "bbc_shared" in sys.modules or getattr(sys, "frozen", False):
        return
    archive = Path(getattr(globals().get("__loader__"), "archive", "") or "")
    if archive.is_file():
        return
    root = Path(__file__).resolve().parent.parent
    if (root / "bbc_shared").is_dir():
        text = str(root)
        if text not in sys.path:
            sys.path.append(text)
