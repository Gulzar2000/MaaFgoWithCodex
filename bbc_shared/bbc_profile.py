"""Shared BBC single-page strategy validation, SN indexing, solo/passive rules, and dialog matching."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .planner import MANUAL_NORMAL_EQUIPS, parse_equip_spec

THIRD_SLOT_KEY = "servant_2_name"
SOLO_CHOICES = ("support", "1", "2", "3")
EQUIPMENT_MODES = ("仅礼装", "冠位助战仅礼装")


def validate_bbc_team_dict(obj, label: str) -> None:
    if not isinstance(obj, dict) or not obj:
        raise ValueError(f"{label} 不是有效的配队对象。")
    if isinstance(obj.get("team"), dict) and "onFieldSvts" in obj["team"]:
        raise ValueError(f"{label} 是 Chaldea 格式，请使用 BBC 配队。")
    if not all(str(obj.get(f"servant_{k}_name") or "").strip() for k in range(3)):
        raise ValueError(f"{label} 的 BBC 前三位不能为空。")
    if type(obj.get("assistIdx")) is not int or obj["assistIdx"] not in (0, 1, 2):
        raise ValueError(f"{label} 的助战位置不明确，请确认 BBC 在前排第 1～3 位指定了助战。")


def read_single_page(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if set(data) != {"page0"}:
        raise ValueError("自由第三位要求 BBC 仅开一个策略页")
    return data["page0"]


def index_servants_by_sn(servants: dict) -> dict[str, list[str]]:
    by_id: dict[str, list[str]] = {}
    for name, item in servants.items():
        if isinstance(item, dict):
            sn = str(item.get("SN", ""))
            if sn.isdigit():
                by_id.setdefault(str(int(sn)), []).append(name)
    return by_id


def validate_passive_third(page: dict) -> None:
    if page.get("server") != "CH" or type(page.get("assistIdx")) is not int or page["assistIdx"] not in (0, 1):
        raise ValueError("自由第三位仅支持国服、第一或第二位助战")
    if not all(isinstance(page.get(f"servant_{i}_name"), str) and page[f"servant_{i}_name"].strip() for i in range(3)):
        raise ValueError("请先在 BBC 填满前排三人")
    if page.get("specialKeys") or not page.get("round1_turns"):
        raise ValueError("需要普通周回策略")
    for key, actions in page.items():
        if not key.startswith("round") or actions in (None, [], "", 0):
            continue
        if key.endswith("_turns"):
            if type(actions) is not int or actions <= 0:
                raise ValueError(f"{key} 回合数无效 {actions}")
            continue
        if key.endswith(("_skill", "_extraSkill")):
            if not isinstance(actions, list):
                raise ValueError(f"{key} 含非列表操作 {actions}")
            for action in actions:
                parts = action if isinstance(action, list) else [action]
                if (
                    len(parts) not in (1, 2)
                    or any(type(x) is not int for x in parts)
                    or parts[0] not in (1, 2, 3, 4, 5, 6, 10, 11, 12)
                    or (len(parts) == 2 and parts[1] not in (1, 2))
                ):
                    raise ValueError(f"{key} 含第三人操作、换人或特殊技能 {action}")
        elif key.endswith("_np") and isinstance(actions, list) and all(type(n) is int and n in (1, 2) for n in actions):
            continue
        else:
            raise ValueError(f"{key} 可能依赖第三人，暂不支持条件、高级配卡或第三人宝具")


def resolve_passive_third(page: dict, by_sn: dict[str, list[str]], front_ids) -> str:
    validate_passive_third(page)
    support = page["assistIdx"]
    fixed = 1 - support
    if len(front_ids) < 3 or front_ids[support] not in ("", None):
        raise ValueError("BBC 前两位与 CSV 固定从者或助战位置不符")
    fixed_sn = str(front_ids[fixed])
    if not fixed_sn.isdigit() or int(fixed_sn) < 1:
        raise ValueError("BBC 前两位与 CSV 固定从者或助战位置不符")
    if page[f"servant_{fixed}_name"] not in by_sn.get(str(int(fixed_sn)), ()):
        raise ValueError("BBC 前两位与 CSV 固定从者或助战位置不符")
    third_sn = str(front_ids[2])
    if not third_sn.isdigit() or int(third_sn) < 1:
        raise ValueError(f"BBC 第三位 SN 无法唯一匹配 {third_sn}")
    choices = by_sn.get(str(int(third_sn)), [])
    if len(choices) != 1:
        raise ValueError(f"BBC 第三位 SN 无法唯一匹配 {third_sn}")
    return choices[0]


def carry_slot(page: dict, choice: str) -> int:
    """Return a one-based slot. A number explicitly means an owned servant."""
    idx = page.get("assistIdx")
    if type(idx) is not int or idx not in range(3) or choice not in SOLO_CHOICES:
        raise ValueError("一人队需要一个前排助战和明确的主力位置")
    if choice == "support":
        return idx + 1
    slot = int(choice)
    if slot == idx + 1:
        raise ValueError(f"第 {slot} 位是助战，请选择助战主力或其他自有位置")
    return slot


def validate_solo(page: dict, choice: str) -> int:
    slot = carry_slot(page, choice)
    if choice == "support" and page.get("assistMode") in EQUIPMENT_MODES:
        raise ValueError("助战主力需要指定从者，不能使用仅礼装模式")
    if page.get("server") != "CH" or page.get("specialKeys") or not page.get("round1_turns"):
        raise ValueError("一人队仅支持国服普通周回策略")
    for i in range(3):
        name = page.get(f"servant_{i}_name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("请在 BBC 填满前排三人")
    skills = range(3 * slot - 2, 3 * slot + 1)
    for key, actions in page.items():
        if not key.startswith("round") or actions in (None, [], "", 0):
            continue
        if re.fullmatch(r"round[0-9]+_turns", key) and type(actions) is int and actions > 0:
            continue
        match = re.fullmatch(r"round[0-9]+(?:_turn[0-9]+)?_(skill|extraSkill|np)", key)
        if not match or not isinstance(actions, list):
            raise ValueError(f"{key} 含未知条件或高级操作，无法核实一人队")
        for action in actions:
            if match[1] == "np":
                if type(action) is not int or action != slot:
                    raise ValueError(f"{key} 只允许第 {slot} 位主力使用宝具")
                continue
            parts = action if isinstance(action, list) else [action]
            if len(parts) not in (1, 2) or any(type(x) is not int for x in parts):
                raise ValueError(f"{key} 操作 {action} 疑似换人或未知技能")
            code = parts[0]
            if code in range(1, 10) and code not in skills:
                actor = (code - 1) // 3 + 1
                number = (code - 1) % 3 + 1
                raise ValueError(
                    f"主力在第 {slot} 位，手法还使用了第 {actor} 位的技能 {number}。"
                    f"请核对前排模式和 BBC 手法（{key}）。"
                )
            if code not in range(1, 13) or (len(parts) == 2 and parts[1] != slot):
                raise ValueError(f"{key} 操作 {action} 指向非主力或含未知技能")
    return slot


def solo_page(page: dict, by_id: dict[str, list[str]], ids, choice: str) -> dict:
    """by_id maps canonical SN strings to all BBC names. ids use CSV order."""
    slot = validate_solo(page, choice)
    support = page["assistIdx"]
    if len(ids) < 3 or ids[support] not in ("", None):
        raise ValueError("CSV 助战位置与 BBC 不一致")
    result = page.copy()
    for i in range(3):
        if i == support:
            continue
        sn = str(ids[i])
        if not re.fullmatch("[0-9]+", sn) or int(sn) < 1:
            raise ValueError(f"第 {i+1} 位必须有自有从者 ID")
        names = by_id.get(str(int(sn)), ())
        if len(names) != 1 or not isinstance(names[0], str) or not names[0].strip():
            raise ValueError(f"第 {i+1} 位 ID {sn} 无法在 BBC 国服索引中唯一匹配")
        key = f"servant_{i}_name"
        if i + 1 == slot:
            if page[key] != names[0]:
                raise ValueError(f"自有主力第 {slot} 位 ID {sn} 与 BBC 模板不符")
        else:
            result[key] = names[0]
    return result


def equipment_page(page: dict, normal: str = "", grand: str = "") -> dict:
    """Owned carry only. The support name remains a BBC front-slot placeholder."""
    def parse(raw):
        name, mlb = parse_equip_spec(raw or "")
        if name in MANUAL_NORMAL_EQUIPS:
            raise ValueError("仅礼装模式需要具体助战礼装名")
        return name, mlb

    left, left_mlb = parse(normal)
    right, right_mlb = parse(grand)
    result = page.copy()
    if right:
        result.update(
            assistMode="冠位助战仅礼装",
            assistEquip=[[left] if left else None, None, [right]],
        )
    elif left:
        result.update(assistMode="仅礼装", assistEquip=[left, None, None])
    else:
        opts = page.get("assistEquip")
        if not isinstance(opts, list) or len(opts) != 3:
            raise ValueError("请在 CSV 或 BBC 中指定助战礼装")

        def named(x):
            return isinstance(x, str) and bool(x.strip())

        if page.get("assistMode") in ("冠位助战", "冠位助战仅礼装"):
            if opts[1] or not any(opts) or not all(
                x is None or (isinstance(x, list) and x and all(map(named, x))) for x in opts
            ):
                raise ValueError("请指定可识别的冠位助战礼装")
            result["assistMode"] = "冠位助战仅礼装"
        elif any(map(named, opts)) and all(x is None or named(x) for x in opts):
            result["assistMode"] = "仅礼装"
        else:
            raise ValueError("请在 CSV 或 BBC 中指定助战礼装，不能无条件选人")
    if left_mlb or right_mlb:
        if left and right and left_mlb != right_mlb:
            raise ValueError("仅一个冠位子槽要求满破，暂不能可靠设置分槽满破")
        result["fullEquip"] = 1
    result.update(assistTags=[], onlyFriendAssist=0)
    return result


def is_bbc_complete_message(body: str, *, allow_script: bool = True) -> bool:
    if allow_script:
        normalized = re.sub(r"\s+", "", body).replace("！", "!")
        return bool(re.fullmatch(r"页面[0-9]+任务结束!已完成设定次数(?:脚本|刷本)任务!", normalized))
    return bool(re.fullmatch(r"页面\d+任务结束[！!]\s*已完成设定次数刷本任务[！!]", body))
