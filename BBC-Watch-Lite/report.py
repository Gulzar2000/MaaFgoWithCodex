"""排班摘要及脱机可打开的 HTML。没有设备控制代码。"""
from __future__ import annotations
from collections import defaultdict
from csv_schedule import equip_info
from config_store import asset,atomic
from dreamfire_handler import candidates
import json

def summary(s):
    names=defaultdict(set)
    groups=[]
    for seg in s.segments:
        d=seg.summary()
        if seg.support:
            d["support"]={key:seg.support.get(key,"") for key in ("从者","普通礼装","冠位礼装","从者ID","职阶")}
        d["needs"],d["unknown"]=candidates(seg)
        for m in seg.members: names[m.name].add((m.sid,m.job))
        groups.append(d)
    return dict(file=s.path.name,hash=s.digest,encoding=s.encoding,groups=groups,
                total=sum(seg.count for seg in s.segments),tea=sum(seg.count for seg in s.segments if seg.tea),
                ids=len({m.sid for seg in s.segments for m in seg.members}),
                empty=sum(not equip_info(m.normal)[0] for seg in s.segments for m in seg.members),
                teams=list(dict.fromkeys(k.team for k in s.segments)),
                similar={k:sorted(v) for k,v in names.items() if len({t[0] for t in v})>1})

def offline(s,file):
    report=asset("report.html").decode()
    raw=json.dumps(summary(s),ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    atomic(file,report.replace("/*DATA*/null",raw).encode())
