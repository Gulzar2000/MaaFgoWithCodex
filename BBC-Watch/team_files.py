"""隔离 BBC 运行配队与游戏阵容。源文件始终只读。"""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
from config_store import DATA,read_json,write_json,binding
from csv_schedule import equip_info,normalized
from battle_session import check_team
import hashlib,json,ntpath,re

from functools import lru_cache
from bbc_shared.bbc_profile import (
    SOLO_CHOICES as CHOICES,
    index_servants_by_sn,
    resolve_passive_third,
)
from bbc_shared.paths import find_servant_info_table

def enabled(c,page):
    return c.get('third') in CHOICES or c.get('third','auto')=='sync' or (c.get('third','auto')=='auto' and page['assistIdx']!=2 and page['servant_2_name']=='岸波白野(男性)')

def table(c):
    roots=[]
    if c.get('bbc_dir'): roots.append(Path(c['bbc_dir']))
    if c.get('bbc_exe'): roots.append(Path(c['bbc_exe']).parent)
    return find_servant_info_table(roots)

@lru_cache(maxsize=3)
def index(path,digest):
    return index_servants_by_sn(read_json(path))

def lookup(c):
    p=table(c)
    return index(p,hashlib.sha256(p.read_bytes()).digest())

def sync(c,page,seg):
    people=lookup(c)
    ids={m.slot:str(int(m.sid)) for m in seg.members}
    front_ids=[ids.get(i+1,'') for i in range(3)]
    return resolve_passive_third(page,people,front_ids)

def _options(value):
    if value is None: return set()
    if isinstance(value,str): value=[value]
    if not isinstance(value,list) or not all(v is None or isinstance(v,str) for v in value):
        raise ValueError("暂不认识 BBC 的助战礼装格式。请核对配队中的 assistEquip。")
    return {normalized(v) for v in value if v and v.strip()}

def _support_info(obj,seg=None):
    # 独立核对好友槽。自有从者戴冠与否不会改变 BBC 的助战筛选。
    raw=obj.get("assistMode")
    mode=normalized(str(raw or ""))
    tags=obj.get("assistEquip")
    crown=mode in ("冠位助战","冠位","冠位助战仅礼装")
    normal=mode in ("仅礼装","从者礼装","普通助战","常规助战","普通","常规","通常助战")
    if seg is not None and not seg.support:
        return ("普通助战" if normal else "冠位助战" if crown else mode or "沿用 BBC 助战设置"),()
    prefix=f"第 {seg.key} 局" if seg is not None else "当前文件"
    if mode and not (crown or normal):
        raise ValueError(f"{prefix}，无法核实 BBC 的助战模式「{mode}」。请提供该配队样本，未启动战斗。")
    if isinstance(tags,list) and (crown or any(isinstance(a,list) for a in tags)
                                   or (len(tags)==3 and tags[1] is None)):
        if len(tags)>3: raise ValueError(f"{prefix} BBC 助战礼装槽数异常。")
        # 不把固定的牵绊礼装当成可替换的报酬提升礼装。
        left,mid,right=[_options(v) for v in tags+[None]*(3-len(tags))]
    else:
        left,mid,right=_options(tags),set(),set()
    if normal and (mid or right):
        raise ValueError(f"{prefix}的 BBC 普通助战配队仍带额外槽条件，请在 BBC 核实后保存。")
    if not mode and (mid or right):
        raise ValueError(f"{prefix}的 BBC 配队带额外槽，却没有标明助战模式，无法确认是否筛选冠位助战。")
    kind="冠位助战" if crown else "普通助战"
    if seg is not None and kind!=seg.support_kind:
        raise ValueError(f"第 {seg.key} 局需要{seg.support_kind}，绑定的是{kind}。请在「BBC 配队」更换该段的 JSON。")
    return kind,(("普通礼装",left),("冠位礼装",right))

def inspect_team(file):
    """只读单个 BBC 文件，不记录绑定，不需要读取排班。"""
    if not file: raise ValueError("请先选择一个 BBC 配队文件。")
    path=check_team(file)
    obj=read_json(path)
    idx=obj["assistIdx"]
    mode,pairs=_support_info(obj)
    members=" / ".join(str(obj[f"servant_{k}_name"])+("（助战）" if k==idx else "") for k in range(3))
    equip="，".join(f"{k} · {'、'.join(sorted(v))}" for k,v in pairs if v)
    if not obj.get("assistMode"):mode="未标明助战模式"
    raw=obj.get("assistMode","")
    if raw and mode!=raw:mode+="（"+raw+"）"
    return (f"{path.name}　{mode} · 第 {idx+1} 位助战\n{members}\n"
            f"{equip or '没有指定助战礼装'} · fullEquip = {obj.get('fullEquip','未设置')}\n"
            "只读取了文件，未绑定排班，也没有启动 BBC。")

def front_mode(c,seg):
    mode=c.get("team_modes",{}).get(seg.team,c.get("third","auto"))
    if seg.support and seg.support.get("从者ID") and mode not in ("1","2","3"):
        raise ValueError(f"第 {seg.key} 局助战行填写了 ID。仅自有主力一人队可忽略助战身份。")
    return mode

def describe(c,seg,strict=False):
    filename=binding(c,seg)
    if not filename: raise ValueError(f"{seg.team} 未绑定配队。")
    path=check_team(filename)
    obj=read_json(path)
    names=[obj[f"servant_{i}_name"] for i in range(3)]
    if obj["assistIdx"]+1!=seg.support_slot:
        raise ValueError(f"第 {seg.key} 局，CSV 指定第 {seg.support_slot} 位助战，BBC 配队指定第 {obj['assistIdx']+1} 位助战。请核对对应配队，不会自动挪动位置。")
    from bbc_shared.bbc_profile import EQUIPMENT_MODES,equipment_page
    mode=front_mode(c,seg)
    original=obj
    owned=mode in ("1","2","3")
    if owned:
        friend=seg.support or {}
        try:
            obj=equipment_page(obj,friend.get("普通礼装"),friend.get("冠位礼装"))
        except ValueError as exc:
            raise ValueError(f"第 {seg.key} 局 · {exc}") from exc
    elif obj.get("assistMode") in EQUIPMENT_MODES and enabled(dict(c,third=mode),obj):
        raise ValueError(f"第 {seg.key} 局助战参与手法，需要指定从者。仅礼装样板请配合自有主力使用。")
    kind,pairs=_support_info(obj,None if owned else seg)
    out={"names":names,"mode":kind,"warnings":[],"rebase":[]}
    if owned:
        out["mode"]=obj["assistMode"]
        names[obj["assistIdx"]]="任意助战"
        filters="、".join(k+" "+"/".join(sorted(v)) for k,v in pairs if v)
        out["warnings"].append(filters+"。满破筛选 fullEquip = "+str(obj.get("fullEquip","未设置"))+"，请在 BBC 核实。")
        out["limit_notice"]=True
    c=dict(c,third=mode)
    if mode in CHOICES:
        from bbc_shared.bbc_profile import solo_page,validate_solo
        ids=[""]*3
        for member in seg.members:
            if member.slot<=3: ids[member.slot-1]=member.sid
        try:
            slot=validate_solo(obj,mode)
            page=solo_page(obj,lookup(c),ids,mode)
        except ValueError as exc:
            raise ValueError(f"第 {seg.key} 局 · {exc}") from exc
        out["updates"]={k:v for k,v in page.items() if k not in original or v!=original[k]}
        for i in range(3):
            if i!=page["assistIdx"]: names[i]=page[f"servant_{i}_name"]
        out["mode"]+=f" · 一人队主力在第 {slot} 位"
    elif enabled(c,obj):
        try:
            names[2]=sync(c,obj,seg)
            out["updates"]={"servant_2_name":names[2]}
        except ValueError as ex:
            if strict: raise
            out["blocked"]=True
            out["warnings"].append("第三位占位尚未同步，禁止启动。"+str(ex))
    if seg.support:
        for label,options in pairs:
            expected,limit=equip_info(seg.support.get(label,""))
            if not expected: continue
            if options!={normalized(expected)}:
                raise ValueError(f"第 {seg.key} 局 BBC 助战{label}与 CSV 不一致，应为「{expected}」。")
            if limit and obj.get("fullEquip") in (None,False,0,"0","") and not out.get("limit_notice"):
                out["limit_notice"]=True
                val=obj.get("fullEquip")
                shown="未设置" if val in (None,"") else f"为 {val}"
                out["warnings"].append(f"CSV 要求满破。BBC 配置 fullEquip {shown}，请在 BBC 内核实筛选，程序不修改这个值。")
    for tag in obj.get("assistTags") or []:
        if not isinstance(tag,str) or Path(tag).is_file(): continue
        name=ntpath.basename(tag)
        candidates=[]
        for base in [Path(c["bbc_dir"]) if c["bbc_dir"] else None,path.parent.parent]:
            if not base: continue
            for r in (base,base.parent.parent):
                f=r/"assets/assist/assist_tags"/name
                if f.is_file(): candidates.append(f.resolve())
        if len(set(candidates))==1:
            out["rebase"].append((tag,str(candidates[0])))
        elif strict:
            raise ValueError(f"找不到 BBC 助战标签图片「{name}」。请在 BBC 重新选好标签并保存配队。")
        else: out["warnings"].append("请检查本机 BBC 助战标签文件 "+name)
    return out

def runtime_team(c,seg):
    info=describe(c,seg,True)
    src=check_team(binding(c,seg))
    if not info["rebase"] and not info.get("updates"): return src
    obj=read_json(src)
    translate=dict(info["rebase"])
    obj.update(info.get("updates",{}))
    if translate: obj["assistTags"]=[translate.get(item,item) for item in obj["assistTags"]]
    outfile=DATA/"runtime"/(hashlib.sha256(json.dumps(obj,sort_keys=True).encode()).hexdigest()[:18]+".json")
    write_json(outfile,obj)
    return outfile

def ce(e,old=None):
    if e is None: return dict(id=None,limitBreak=False,lv=0)
    if isinstance(old,dict) and old.get("id")==e.eid and old.get("limitBreak")==e.mlb: return deepcopy(old)
    return dict(id=e.eid,limitBreak=e.mlb,lv=1)

def chaldea_group(seg,base,catalog):
    # 保留模板的关卡、战斗序列、助战及同 ID 的养成数据。不为新从者猜测养成数据。
    out=deepcopy(base)
    team=out.get("team",{})
    old=list(team.get("onFieldSvts") or [])+list(team.get("backupSvts") or [])
    slot=seg.support_slot-1
    friends=[i for i,row in enumerate(old) if isinstance(row,dict) and row.get("supportType")=="friend"]
    if len(old)!=6 or len(team.get("onFieldSvts") or [])!=3 or friends!=[slot]:
        raise ValueError(f"第 {seg.key} 局需要六个槽位且第 {slot+1} 位是唯一好友的 Chaldea 模板。")
    for member in seg.members:
        pos=member.slot-1
        if old[pos] and old[pos].get("svtId")!=int(member.sid):
            raise ValueError(f"第 {seg.key} 局第 {pos+1} 位与 Chaldea 固定成员冲突。")
    if seg.support:
        friend=old[slot]
        extra=bool(friend.get("grandSvt") or any((friend.get(k) or {}).get("id") for k in ("equip2","equip3")))
        if (seg.support_kind=="普通助战" and extra) or (seg.support_kind=="冠位助战" and friend.get("grandSvt") is False):
            raise ValueError(f"第 {seg.key} 局要求{seg.support_kind}，请使用对应助战类型的 Chaldea 模板。")
        for k,col in (("equip1","普通礼装"),("equip3","冠位礼装")):
            e=catalog.equip(seg.support.get(col,""))
            if not e: continue
            prev=friend.get(k) or {}
            if prev.get("id")!=e.eid or bool(prev.get("limitBreak"))!=e.mlb:
                raise ValueError(f"Chaldea 模板的助战{col}与 CSV 不一致。")
    roster=list(old)
    for member in seg.members:
        catalog.servant(member)
        if member.manual_normal:
            raise ValueError("其它五星由游戏内手动装备，导出 Chaldea 前请先填写具体礼装。")
        a=catalog.equip(member.normal)
        b=catalog.equip(member.grand)
        existing=old[member.slot-1] or {}
        x=deepcopy(existing)
        x.update(svtId=int(member.sid),supportType="none",equip1=ce(a,existing.get("equip1")),grandSvt=bool(b))
        x.update(ceId=x["equip1"]["id"],ceLimitBreak=x["equip1"]["limitBreak"],ceLv=x["equip1"]["lv"])
        if b: x["equip3"]=ce(b,existing.get("equip3"))
        else:
            x.pop("equip3",None)
            x.pop("equip2",None)
        # 仅在导出的戴冠成员中保留同 ID 的固定牵绊礼装。原模板只读。
        roster[member.slot-1]=x
    team.update(onFieldSvts=roster[:3],backupSvts=roster[3:])
    return out

def export(c,s,catalog,template):
    src=Path(template)
    if not src.is_file(): raise ValueError("请先选择一个 Chaldea 模板。")
    base=read_json(src)
    plan=[]
    for seg in s.segments:
        front_mode(c,seg)
        plan.append((seg,chaldea_group(seg,base,catalog)))
    folder=DATA/"chaldea"/(s.digest[:12]+"_"+hashlib.sha256(src.read_bytes()).hexdigest()[:8])
    for i,(seg,doc) in enumerate(plan,1):
        write_json(folder/f"{i:03d}_{seg.key}.json",doc)
    return folder
