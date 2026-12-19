"""只计算 10～14 的解锁候选。达标不是解锁的必要条件。"""
from csv_schedule import flag, EMPTY
import _shared

_shared.ensure()
from bbc_shared.planner import parse_bond_level

def parse_level(value):
    return parse_bond_level(value, strict_prefix=False)

def candidates(seg):
    needs,unknown=[],[]
    for m in seg.members:
        cap,met=flag(m.maxed),flag(m.met)
        level=parse_level(m.level)
        target=parse_level(m.met) if met is None else None
        if cap is True or parse_level(m.maxed)==15 or level==15 or target==15: continue
        if (m.maxed not in EMPTY and cap is None) or (m.level not in EMPTY and level is None):
            unknown.append(m.sid)
            continue
        if level is None: level=target
        if level is not None:
            if 10<=level<=14: needs.append((m.sid,m.name,level))
        elif met is True or (met is None and m.met not in EMPTY):
            unknown.append(m.sid)
    return needs,unknown

def handle(seg,c):
    if not c["dreamfire"]: return ""
    needs,unknown=candidates(seg)
    notes=[f"{name}（ID {sid}，羁绊 {lv}）" for sid,name,lv in needs]
    if unknown: notes.append("达标信息需核实的 ID "+ "、".join(unknown))
    if notes: return "梦火已暂停。请人工核对并处理后回到关卡页。"+"、".join(notes)
    return ""
