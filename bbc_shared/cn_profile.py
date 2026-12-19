"""CN 1280x720 numerical UI signatures shared across BBC-Watch and BBC-Watch-Lite."""
from __future__ import annotations

import json
from functools import lru_cache

from .paths import load_asset_bytes
from .viewport import BlankFrame, _cv_np, normalize_pil

SERVANT_SLOT_X = (41, 241, 440, 654, 854, 1055)
GRAND_POINTS = {"normal": [390 / 1279, 310 / 719], "fixed": [640 / 1279, 310 / 719], "extra": [890 / 1279, 310 / 719]}
GRAND_BOXES = {"normal": (296, 268, 188, 85), "fixed": (546, 268, 188, 85), "extra": (796, 268, 188, 85)}
BANDS = {
    "title": (527, 97, 225, 40),
    "left": (333, 235, 118, 30),
    "middle": (580, 235, 120, 30),
    "right": (806, 235, 169, 30),
    "apply": (799, 543, 83, 40),
    "team": (1044, 6, 226, 57),
    "support": (116, 179, 103, 32),
    "edit": (194, 656, 58, 46),
    "support_heading": (1038, 6, 231, 56),
    "support_bar": (741, 101, 137, 56),
    "equipment": (1051, 274, 161, 58),
    "member": (1040, 7, 230, 57),
    "report": (962, 6, 315, 57),
    "sorting": (1042, 106, 162, 47),
    "clear": (112, 530, 83, 30),
}


def cut(im, box):
    x, y, w, h = box
    return im[y : y + h, x : x + w]


def match_template(im, tpl, box=(0, 0, 1280, 720), top=False, threshold=0.9):
    cv, np = _cv_np()
    region = cut(im, box)
    h, w = tpl.shape[:2]
    if h > region.shape[0] or w > region.shape[1] or cv.meanStdDev(tpl)[1].max() < 4:
        return -1, (0, 0)
    values = cv.matchTemplate(region, tpl, cv.TM_CCOEFF_NORMED)
    _, score, _, p = cv.minMaxLoc(values)
    if top and score >= threshold:
        y = int(np.where(values >= threshold)[0][0])
        x = int(values[y].argmax())
        p = (x, y)
        score = float(values[y, x])
    return score, (box[0] + p[0] + w // 2, box[1] + p[1] + h // 2)


@lru_cache(maxsize=1)
def data():
    return json.loads(load_asset_bytes("cn_signatures.json"))


def features(im, box):
    cv, np = _cv_np()
    a = cv.cvtColor(cut(im, box), cv.COLOR_BGR2GRAY)
    a = cv.resize(a, (44, 12), interpolation=cv.INTER_AREA).astype(np.float32)
    a = (a - a.mean()) / max(8.0, float(a.std()))
    return (np.clip(a, -3.9, 3.9) * 30).round().astype("int8")


@lru_cache(maxsize=32)
def reference(key):
    _, np = _cv_np()
    target = np.asarray(data()[key], np.float32).ravel()
    return target, np.linalg.norm(target)


def scores(im, keys):
    _, np = _cv_np()
    vals = {}
    for k in keys:
        a = features(im, BANDS[k]).astype(np.float32).ravel()
        b, norm = reference(k)
        denom = float(np.linalg.norm(a) * norm)
        vals[k] = float(a @ b) / denom if denom > 0 else 0.0
    return vals


def is_grand(im) -> bool:
    if scores(im, ["title"])["title"] < 0.83:
        return False
    return min(scores(im, ("left", "middle", "right", "apply")).values()) > 0.81


def is_confirm(im) -> bool:
    return min(scores(im, ("team", "edit")).values()) > 0.84


def support_one(im) -> bool:
    return scores(im, ("support",))["support"] > 0.84


def support_badges(im) -> list[int]:
    _, np = _cv_np()
    x, y, w, h = BANDS["support"]
    ref, norm = reference("support")
    out = []
    for i, left in enumerate(SERVANT_SLOT_X, 1):
        a = features(im, (left + x - SERVANT_SLOT_X[0], y, w, h)).astype(np.float32).ravel()
        if float(a @ ref) / max(1.0, float(np.linalg.norm(a) * norm)) > 0.86:
            out.append(i)
    return out


def is_support(im) -> bool:
    return min(scores(im, ("support_heading", "support_bar")).values()) > 0.82


@lru_cache(maxsize=1)
def _support_icon():
    _, np = _cv_np()
    return np.array(data()["support_button"], dtype=np.uint8)


def first_support_button(im):
    if not is_support(im):
        return None
    cv, _ = _cv_np()
    area = cv.cvtColor(cut(im, (1050, 175, 163, 158)), cv.COLOR_BGR2GRAY)
    score, offset = match_template(area, _support_icon(), (0, 0, 163, 158))
    pt = offset[0] + 1050, offset[1] + 175
    if score < 0.84 or not (1100 <= pt[0] <= 1170 and 204 <= pt[1] <= 303):
        return None
    b, g, r = im[pt[1] - 18 : pt[1] + 18, pt[0] - 39 : pt[0] + 39].mean(axis=(0, 1))
    if b - r < 35 or b < 112:
        return None
    return pt


@lru_cache(maxsize=1)
def star_template():
    _, np = _cv_np()
    return np.array(data()["star"], dtype=np.uint8)


def equip_star(im, box) -> bool:
    x, y, w, h = box
    x0, y0 = x + w - 14, y + h - 16
    score, (cx, cy) = match_template(im, star_template(), (x0 - 12, y0 - 12, 25, 25))
    b, g, r = im[cy - 3 : cy + 3, cx - 3 : cx + 3].mean(axis=(0, 1))
    return bool(score > 0.64 and abs(cx - x0) <= 3 and abs(cy - y0) <= 3 and min(g, r) > 211 and min(g, r) - b > 48)


def list_type(im) -> str:
    anchors = scores(im, ("equipment", "member", "report"))
    if anchors["member"] > 0.84 and anchors["equipment"] < 0.75:
        return "servant"
    if anchors["equipment"] > 0.82 or anchors["report"] > 0.86:
        return "equip"
    return ""


def identify(im) -> str:
    if is_grand(im):
        return "冠位三礼装弹窗"
    if is_confirm(im):
        return "队伍确认页"
    if is_support(im):
        return "助战选择页"
    return {"servant": "队员选择页", "equip": "礼装选择页", "": "未识别，请检查画面"}[list_type(im)]


def identify_pil(im) -> str:
    try:
        cropped, _ = normalize_pil(im, (1280, 720))
    except BlankFrame:
        return "切页/纯色过渡帧"
    except ValueError:
        return "未识别（非有效横屏视口）"
    cv, np = _cv_np()
    bgr = cv.cvtColor(np.asarray(cropped), cv.COLOR_RGB2BGR)
    return identify(bgr)
