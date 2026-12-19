"""Locate the sibling bbc_shared package without shadowing local modules."""
from pathlib import Path
import sys


def ensure():
    if "bbc_shared" in sys.modules:
        return
    root = Path(__file__).resolve().parent.parent
    if (root / "bbc_shared").is_dir():
        text = str(root)
        if text not in sys.path:
            sys.path.append(text)
