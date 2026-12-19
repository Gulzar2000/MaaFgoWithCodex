"""Shared dual-template overflow detection with lazy PIL and OpenCV/NumPy imports."""
from __future__ import annotations

import io
from functools import lru_cache

from .paths import load_asset_bytes
from .viewport import BlankFrame, normalize_pil

OVERFLOW_BOXES = {
    "full": (441, 147, 826, 275),
    "enter": (271, 449, 423, 497),
}
OVERFLOW_TOLERANCE = 7
OVERFLOW_ENTER_TAP = (345, 474)


def overflow_template_bytes(key: str) -> bytes:
    if key not in OVERFLOW_BOXES:
        raise KeyError(f"Unknown overflow template: {key}")
    return load_asset_bytes(f"overflow/{key}.png")


@lru_cache(maxsize=None)
def overflow_template_pil(key: str):
    from PIL import Image

    with Image.open(io.BytesIO(overflow_template_bytes(key))) as src:
        return src.convert("RGB")


def is_overflow_pil(im, tolerance: float = OVERFLOW_TOLERANCE) -> bool:
    if im is None:
        return False
    try:
        normalized, _ = normalize_pil(im, (1280, 720))
    except (BlankFrame, ValueError):
        return False
    from PIL import ImageChops, ImageStat

    for key, box in OVERFLOW_BOXES.items():
        delta = ImageChops.difference(normalized.crop(box), overflow_template_pil(key))
        if max(ImageStat.Stat(delta).mean) > tolerance:
            return False
    return True


@lru_cache(maxsize=1)
def overflow_samples_bgr():
    import cv2
    import numpy as np

    samples = []
    for key in ("full", "enter"):
        data = overflow_template_bytes(key)
        tpl = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if tpl is None:
            raise ValueError(f"Failed to decode overflow template: {key}")
        x, y = OVERFLOW_BOXES[key][:2]
        samples.append((x, y, tpl))
    return samples


def is_overflow_bgr(im, tolerance: float = OVERFLOW_TOLERANCE) -> bool:
    if im is None or im.shape[:2] != (720, 1280):
        return False
    for x, y, tpl in overflow_samples_bgr():
        h, w = tpl.shape[:2]
        if abs(im[y : y + h, x : x + w].astype("int16") - tpl).mean(axis=(0, 1)).max() > tolerance:
            return False
    return True
