"""Shared fgo-bond-planner CSV constants and parsing primitives (stdlib only)."""
from __future__ import annotations

import re
import unicodedata

YES_FLAGS = frozenset({"开", "开启", "使用", "是", "有", "启用", "1", "true", "on", "√", "✓", "已达标", "达标", "已开启", "使用茶壶"})
NO_FLAGS = frozenset({"关", "关闭", "不使用", "否", "无", "禁用", "0", "false", "off", "×", "✗", "未达标", "未开启", "不使用茶壶"})
EMPTY_VALUES = frozenset({"", "-", "—", "无", "空", "无礼装", "未装备", "/", "不限", "无要求"})
MANUAL_NORMAL_EQUIPS = frozenset({"其它五星", "其他五星"})
SUPPORT_NAMES = frozenset({"助战", "好友助战", "普通助战", "冠位助战", "SUPPORT", "Support"})


def parse_flag(value: str) -> bool | None:
    s = value.strip().lower()
    return True if s in YES_FLAGS else False if s in NO_FLAGS else None


def parse_tea_mode(value: str) -> bool:
    if value in ("使用", "开启", "开"):
        return True
    if value in ("", "不使用", "关闭", "关"):
        return False
    raise ValueError("未知茶壶选项 " + value)


def normalize_name(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip()


def parse_equip_spec(raw: str) -> tuple[str, bool]:
    """Keep original CE name and only split an explicit trailing MLB marker."""
    raw = raw.strip()
    if raw in EMPTY_VALUES:
        return "", False
    m = re.fullmatch(r"(.+?)\s*[·•]\s*满破", raw)
    return (m.group(1).strip(), True) if m else (raw, False)


def is_manual_normal_equip(raw: str) -> bool:
    return parse_equip_spec(raw or "")[0] in MANUAL_NORMAL_EQUIPS


def is_support_name(name: str) -> bool:
    return (name or "").strip() in SUPPORT_NAMES


def parse_positive_int(value: str, label: str) -> int:
    if not re.fullmatch(r"[0-9]{1,15}", value) or int(value) <= 0:
        raise ValueError(f"{label} 应是正整数，实际为「{value}」。")
    return int(value)


def parse_bond_level(value: str, *, strict_prefix: bool = False) -> int | None:
    text = value.strip()
    if strict_prefix:
        m = re.fullmatch(r"Lv\.\s*(\d+)", text)
        return int(m[1]) if m else None
    m = re.fullmatch(r"(?:lv\.?\s*)?([0-9]{1,2})(?:级)?", text.lower())
    return int(m.group(1)) if m and 0 <= int(m.group(1)) <= 15 else None


def decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    encodings = ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
    for enc in encodings:
        try:
            return raw.decode(enc), enc
        except UnicodeError:
            pass
    raise ValueError("无法读取编码。请另存为 CSV UTF-8。")
