"""Shared landscape viewport detection, border cropping, and blank-frame handling."""
from __future__ import annotations

from dataclasses import dataclass


def valid_xy(xy) -> bool:
    return (
        isinstance(xy, (list, tuple))
        and len(xy) == 2
        and all(type(n) in (float, int) and 0 <= n <= 1 for n in xy)
    )


class BlankFrame(ValueError):
    """Transition or solid-color frame. Never locate targets or replay taps on it."""


def _cv_np():
    try:
        import cv2
        import numpy as np
    except ImportError as e:
        raise RuntimeError("当前 Python 缺少 OpenCV 或 NumPy，请用 MaaFgo 内的 python 启动。") from e
    return cv2, np


@dataclass(frozen=True)
class Viewport:
    x: int
    y: int
    w: int
    h: int

    def pixel(self, xy) -> tuple[int, int]:
        if not valid_xy(xy):
            raise ValueError("坐标不在有效游戏画面内。")
        return self.x + round(xy[0] * (self.w - 1)), self.y + round(xy[1] * (self.h - 1))

    def ratio(self, x: int, y: int) -> tuple[float, float]:
        p = ((x - self.x) / (self.w - 1), (y - self.y) / (self.h - 1))
        if not valid_xy(p):
            raise ValueError("点击落在边框。")
        return p

    def map_point(self, x: float, y: float, base_w: int = 1280, base_h: int = 720) -> tuple[int, int]:
        return self.x + round(x * self.w / base_w), self.y + round(y * self.h / base_h)

    def crop(self, im):
        cv, _ = _cv_np()
        box = im[self.y : self.y + self.h, self.x : self.x + self.w]
        if box.shape[:2] == (720, 1280):
            return box
        return cv.resize(box, (1280, 720), interpolation=cv.INTER_AREA if self.w >= 1280 else cv.INTER_LINEAR)

    def crop_pil(self, im, size: tuple[int, int] = (1280, 720)):
        rgb = im.convert("RGB")
        cropped = rgb.crop((self.x, self.y, self.x + self.w, self.y + self.h))
        if cropped.size == size:
            return cropped
        return cropped.resize(size)


def infer_viewport(im) -> Viewport:
    """Detect continuous black or blue letterbox/pillarbox bands on an OpenCV BGR image."""
    cv, _ = _cv_np()
    h, w = im.shape[:2]
    if w < h or h < 180:
        raise ValueError(f"需要完整的横屏截图，当前为 {w}×{h}。")
    small = cv.resize(im, (min(480, w), min(270, h)), interpolation=cv.INTER_AREA)
    if cv.meanStdDev(small)[1].max() < 6:
        raise BlankFrame("截到纯色或黑屏，请等待游戏显示。")

    def bands_for(a):
        b, g, r = cv.split(a)
        blue = (b.astype("int16") > r.astype("int16") + 15) & (b.astype("int16") >= g.astype("int16") + 4)
        dark = (b < 26) & (g < 26) & (r < 26)
        uniform = a.astype("float32").std(axis=1).max(axis=1) < 22
        return (dark.mean(axis=1) > 0.985) | ((blue.mean(axis=1) > 0.965) & uniform)

    def edge(a):
        start, step = 0, 4
        while start < len(a):
            bands = bands_for(a[start : start + step])
            if not bands.all():
                return start + int(bands.argmin())
            start += len(bands)
            step = min(128, step * 4)
        return start

    def border(a):
        return edge(a), edge(a[::-1])

    if w / h >= 16 / 9:
        left, right = border(im[h // 5 : h * 4 // 5].transpose(1, 0, 2))
        top, bottom = border(im[:, w // 5 : w * 4 // 5])
    else:
        top, bottom = border(im[:, w // 5 : w * 4 // 5])
        left, right = border(im[h // 5 : h * 4 // 5].transpose(1, 0, 2))
    width, height = w - left - right, h - top - bottom

    def aspect_ok(a, b):
        return b > 0 and abs(a - 16 * b / 9) <= max(3, 0.004 * a)

    if width * 9 == height * 16 and min(width, height) > 160 and width > w * 0.55 and height > h * 0.55:
        return Viewport(left, top, width, height)
    if w * 9 != h * 16:
        def solid(a):
            color = a[0, len(a[0]) // 2]
            b, g, r = map(int, color)
            if not (max(b, g, r) < 26 or (b > r + 15 and b >= g + 4)):
                return 0
            for start in range(0, len(a), 32):
                same = (a[start : start + 32] == color).all(axis=(1, 2))
                if not same.all():
                    return start + int(same.argmin())
            return len(a)

        cols = im[h // 5 : h * 4 // 5].transpose(1, 0, 2)
        rows = im[:, w // 5 : w * 4 // 5]
        l, r = solid(cols), solid(cols[::-1])
        t, b = solid(rows), solid(rows[::-1])
        cw, ch = w - l - r, h - t - b
        if cw * 9 == ch * 16 and cw > w * 0.55 and ch > max(160, h * 0.55):
            return Viewport(l, t, cw, ch)
    if aspect_ok(w, h):
        return Viewport(0, 0, w, h)
    if aspect_ok(width, height) and min(width, height) > 160 and width > w * 0.55 and height > h * 0.55:
        return Viewport(left, top, width, height)
    if w / h > 16 / 9:
        delta = w - round(h * 16 / 9)
        if abs(left + right - delta) <= 4:
            return Viewport(left, 0, w - left - right, h)
    else:
        delta = h - round(w * 9 / 16)
        if abs(top + bottom - delta) <= 4:
            return Viewport(0, top, w, h - top - bottom)
    raise ValueError(f"未能确认 {w}×{h} 的黑边或蓝边，已停止。可先将 MuMu 改为 16∶9。")


def infer_viewport_pil(im) -> Viewport:
    if im is None:
        raise ValueError("截图为空。")
    cv, np = _cv_np()
    bgr = cv.cvtColor(np.asarray(im.convert("RGB")), cv.COLOR_RGB2BGR)
    return infer_viewport(bgr)


def normalize_pil(im, size: tuple[int, int] = (1280, 720)):
    vp = infer_viewport_pil(im)
    return vp.crop_pil(im, size), vp


def is_blank_pil(im) -> bool:
    try:
        infer_viewport_pil(im)
    except BlankFrame:
        return True
    except ValueError:
        return False
    return False
