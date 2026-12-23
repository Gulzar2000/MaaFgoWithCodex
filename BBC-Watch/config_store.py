"""FGOShift. 外部资源、个人设置、检查点分开存放。"""
from __future__ import annotations
import json
import os
import sys
import zipfile
from pathlib import Path
import _shared

_shared.ensure()
from bbc_shared.paths import (
    atomic_write as atomic,
    find_adb_exe,
    find_maafgo_root,
    find_resource_root,
    read_json,
    write_json,
)
from bbc_shared.viewport import valid_xy

VERSION = "0.2.0"
FROZEN = bool(getattr(sys, "frozen", False))
ARCHIVE = Path(getattr(globals().get("__loader__"), "archive", "") or ".")
ZIPPED = ARCHIVE.is_file() and not FROZEN
HOME = (Path(sys.executable) if FROZEN else ARCHIVE if ZIPPED else Path(__file__)).resolve().parent
DATA = Path(os.environ.get("FGOSHIFT_HOME") or (Path(os.environ.get("LOCALAPPDATA") or HOME) / "FGOShiftData"))
SETTINGS = DATA / "settings.json"
PROGRESS = DATA / "progress.json"

def asset(name):
    if ZIPPED:
        with zipfile.ZipFile(ARCHIVE) as z:
            return z.read(name)
    return (Path(getattr(sys, "_MEIPASS", HOME)) / name).read_bytes()

def guess_root():
    return find_maafgo_root(HOME)

def defaults():
    root = guess_root()
    bbc = HOME/"runtime/BBchannel"
    if not bbc.is_dir(): bbc = root/"BBchannel"
    adb = str(find_adb_exe(root=root, bbc_dir=bbc) or "")
    return dict(root=str(root), resource="", bbc_dir=str(bbc) if bbc.is_dir() else "",
                bbc_exe="", host="127.0.0.1", port=25001, adb=adb, serial="", connect=True,
                csv="", chaldea="", latest=False, teams={}, segments={}, apple="keep", start_segment=1,
                ai_recover=False, ai_provider="codex", ai_full_access=False, ai_budget=10, ai_quest="", entry=None, grand={}, dreamfire=False, ember="pause", storage="pause",
                return_steps=0, third="auto", team_modes={}, stars=[], max_pages=35, max_minutes=180, direct_edit=False, desktop_alerts=True)

def validate(raw):
    c=defaults()
    if not isinstance(raw,dict) or set(raw)-set(c):
        raise ValueError("设置项无法识别，请检查 settings.json。")
    for key, value in raw.items():
        if key=="entry":
            if value is not None and not valid_xy(value):
                raise ValueError("进本位置必须在画面内。")
        elif type(value)!=type(c[key]):
            raise ValueError(f"设置格式不正确，字段 {key}")
        c[key]=value
    for key, limit in (("ai_budget",100),("port",65535),("start_segment",1000000),("max_pages",300),("max_minutes",1440)):
        if not 1<=c[key]<=limit:
            raise ValueError(f"{key} 必须是 1 至 {limit} 的整数。")
    if len(c["ai_quest"])>100: raise ValueError("原关卡名称最多 100 字。")
    if c["ai_provider"] not in ("codex","agy"): raise ValueError("AI 引擎选项无效。")
    if not c["host"].strip(): raise ValueError("请填写 BBC 地址。")
    if c["apple"] not in ("keep","gold","silver","blue","copper"): raise ValueError("苹果选项无效。")
    if not 0<=c["return_steps"]<=5: raise ValueError("回程最多五步。")
    modes=("auto","sync","fixed","support","1","2","3")
    if c["third"] not in modes or any(v not in modes for v in c["team_modes"].values()):
        raise ValueError("前排模式无效。")
    if c["ember"] not in ("pause","store") or c["storage"] not in ("pause","sell"):
        raise ValueError("仓库策略无效。")
    if any(type(x)!=int or x not in (1,2,3,4) for x in c["stars"]):
        raise ValueError("预留贩卖星级只允许 1 至 4 星。")
    if c["storage"]=="sell" and not c["stars"]: raise ValueError("请至少选择一个种火星级。")
    for items in (c["segments"],c["teams"]):
        if any(not isinstance(v,str) or not v.strip() for v in items.values()):
            raise ValueError("请检查配队文件路径。")
    if any(k not in ("normal","fixed","extra") or not valid_xy(v) for k,v in c["grand"].items()):
        raise ValueError("冠位标记无效。")
    return c

def load():
    if not SETTINGS.exists(): return defaults()
    raw=read_json(SETTINGS)
    if isinstance(raw,dict) and 'return_steps' not in raw:
        raw.update(ember="pause",storage="pause",stars=[])
    return validate(raw)

def save(raw):
    c=validate(raw)
    write_json(SETTINGS,c)
    return c

def resource_root(c):
    return find_resource_root(Path(c["root"]), explicit=c["resource"], extra_candidates=(HOME/"resource",), prefer_assets=False)

def resolve_csv(c):
    if not c["csv"].strip(): raise ValueError("请先选择 CSV 文件或使用示例排班。")
    p=Path(c["csv"].strip()).expanduser()
    if c["latest"]:
        folder=p if p.is_dir() else p.parent
        choices=sorted(((f.stat().st_mtime_ns,f) for f in folder.glob("羁绊轮换*.csv") if f.is_file()),reverse=True)
        if not choices: raise ValueError("所选目录没有以“羁绊轮换”开头的 CSV。")
        if len(choices)>1 and choices[0][0]==choices[1][0]: raise ValueError("最新的两份排班修改时间相同，请手动指定。")
        p=choices[0][1]
    if not p.is_file() or p.suffix.lower()!=".csv": raise ValueError(f"找不到 CSV 文件 {p}")
    return p.resolve()

def binding(c,seg):
    return c["segments"].get(seg.key) or c["teams"].get(seg.team,"")

def sample_path():
    path=DATA/"examples"/"演示轮换.csv"
    if not path.exists() or path.read_bytes()!=asset("samples/demo.csv"):
        atomic(path,asset("samples/demo.csv"))
    return path
