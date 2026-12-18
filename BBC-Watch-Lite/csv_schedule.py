"""顺序流式分段。只从 CSV 的位置和 ID 取身份，不依据姓名合并。"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path
import csv, hashlib, io, re, unicodedata

FIELDS="起始局,结束局,位置,从者,普通礼装,冠位礼装,有效羁绊,茶壶,本段达标,本段升至 Lv.15,编队,本段到达等级,战斗形象,礼装形象条件,从者ID,职阶".split(",")
YES={"开","开启","使用","是","有","启用","1","true","on","√","✓","已达标","达标","已开启","使用茶壶"}
NO={"关","关闭","不使用","否","无","禁用","0","false","off","×","✗","未达标","未开启","不使用茶壶"}
EMPTY={"","-","—","无","空","无礼装","未装备","/","不限","无要求"}

def flag(v):
    s=v.strip().lower()
    return True if s in YES else False if s in NO else None

def equip_info(raw):
    """保留原名，只有明确以分隔点结尾的满破标志才拆分。"""
    raw=raw.strip()
    if raw in EMPTY: return "",False
    m=re.fullmatch(r"(.+?)\s*[·•]\s*满破",raw)
    return (m.group(1).strip(),True) if m else (raw,False)

def normalized(name):
    return unicodedata.normalize("NFKC",name).strip()

def positive(v,label):
    if not re.fullmatch(r"[0-9]{1,15}",v) or int(v)<=0:
        raise ValueError(f"{label} 应是正整数，实际为「{v}」。")
    return int(v)

@dataclass(frozen=True)
class Member:
    slot:int
    sid:str
    name:str
    normal:str
    grand:str
    bond:str
    met:str
    maxed:str
    level:str
    form:str
    condition:str
    job:str
    line:int

    @property
    def manual_normal(self):
        return self.normal.strip()=="其它五星"

@dataclass(frozen=True)
class Segment:
    first:int
    last:int
    team:str
    tea:bool
    members:tuple
    support:dict|None=None

    @property
    def key(self): return f"{self.first}-{self.last}"

    @property
    def count(self): return self.last-self.first+1

    @property
    def grand_slots(self):
        # 自有槽位的目标与助战类型完全独立。
        return tuple(m.slot for m in self.members if equip_info(m.grand)[0])

    @property
    def support_slot(self):
        # 旧排班只含 2～6 位时延续第一位助战。其他位置必须由表内助战行指定。
        return int(self.support["位置"]) if self.support else 1

    @property
    def support_kind(self):
        if not self.support: return "按 BBC 配队"
        return "冠位助战" if equip_info(self.support.get("冠位礼装",""))[0] else "普通助战"

    def summary(self):
        return dict(key=self.key, count=self.count, support_kind=self.support_kind,support_slot=self.support_slot,
                    grand_slots=self.grand_slots, **asdict(self))

@dataclass(frozen=True)
class Schedule:
    segments:tuple
    digest:str
    encoding:str
    path:Path

def decode(raw):
    encodings=("utf-16",) if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else ("utf-8-sig","gb18030")
    for enc in encodings:
        try: return raw.decode(enc),enc
        except UnicodeError: pass
    raise ValueError("无法读取编码。请另存为 CSV UTF-8。")

def make_segment(key,rows):
    first,last=key
    out={}
    teams=set()
    switches=set()
    support=None
    occupied=set()
    seen=set()
    for no,d in rows:
        label=f"CSV 第 {no} 行"
        if d["编队"]: teams.add(d["编队"])
        if d["茶壶"]:
            v=flag(d["茶壶"])
            if v is None: raise ValueError(f"{label} 茶壶值无法判断「{d['茶壶']}」。")
            switches.add(v)
        slot=positive(d["位置"],label+" 位置")
        if slot>6 or slot in occupied:
            raise ValueError(f"{label} 位置 {slot} 重复或越界。")
        occupied.add(slot)
        borrowed=d["从者"] in {"助战","好友助战","普通助战","冠位助战","SUPPORT","Support"}
        if borrowed or (slot==1 and not d["从者ID"] and not d["从者"]):
            if support is not None or slot>3:
                raise ValueError(f"{label} 仅支持前排唯一助战。")
            # 助战 ID 在配队模式确定后核对，不纳入自有成员。
            support=d.copy()
            continue
        sid=d["从者ID"]
        canonical=positive(sid,label+" 从者ID")
        if canonical in seen: raise ValueError(f"{label} 同段重复的从者 ID {sid}，请核对。")
        seen.add(canonical)
        if not d["从者"]: raise ValueError(f"{label} 缺少从者名称。")
        out[slot]=Member(slot,sid,d["从者"],d["普通礼装"],d["冠位礼装"],d["有效羁绊"],
            d["本段达标"],d["本段升至 Lv.15"],d["本段到达等级"],d["战斗形象"],d["礼装形象条件"],d["职阶"],no)
    friend=int(support["位置"]) if support else 1
    if support is None and 1 in out:
        raise ValueError(f"第 {first}～{last} 局含有第 1 位自有从者，请在表内明确标出助战行。")
    missing=sorted(set(range(1,7))-{friend}-set(out))
    if missing: raise ValueError(f"第 {first}～{last} 局缺少位置 {missing}。不会移动其他位置来补。")
    if not switches: switches.add(False)  # 计算器整段为空表示关
    if len(teams)!=1 or len(switches)!=1:
        raise ValueError(f"第 {first}～{last} 局的编队名或茶壶开关缺失，或同段中填写不一致。")
    return Segment(first,last,teams.pop(),switches.pop(),tuple(out[i] for i in sorted(out)),support)

def parse_bytes(raw,path=Path("输入.csv")):
    content,enc=decode(raw)
    reader=csv.reader(io.StringIO(content,newline=""),strict=True)
    header=None
    previous=None
    pieces=[]
    rows=[]
    try:
        for values in reader:
            no=reader.line_num
            if not any(v.strip() for v in values): continue
            vals=[v.strip() for v in values]
            if header is None:
                header=vals
                columns=set(header)
                if len(columns)!=len(header) or columns not in (set(FIELDS),set(FIELDS)-{"冠位礼装"}):
                    missing="、".join(x for x in FIELDS if x not in header)
                    extra="、".join(x for x in header if x not in FIELDS)
                    raise ValueError(f"请核对 16 列表头，普通排班可省略冠位礼装列。缺少「{missing or '无'}」，额外「{extra or '无'}」。")
                continue
            if len(vals)!=len(header): raise ValueError(f"第 {no} 行有 {len(vals)} 列，应有 {len(header)} 列。")
            d=dict(zip(header,vals))
            d.setdefault("冠位礼装","")
            if not d["起始局"] and not d["结束局"] and previous:
                key=previous
            else:
                key=tuple(positive(d[k],f"第 {no} 行 {k}") for k in ("起始局","结束局"))
            if key[1]<key[0]: raise ValueError(f"第 {no} 行结束局早于起始局。")
            if key!=previous:
                expected=previous[1]+1 if previous else 1
                if key[0]!=expected: raise ValueError(f"第 {no} 行应从第 {expected} 局开始，实际从第 {key[0]} 局开始。拒绝跳段、重叠和倒序。")
                if rows: pieces.append(make_segment(previous,rows))
                previous,rows=key,[]
            rows.append((no,d))
    except csv.Error as e:
        raise ValueError(f"CSV 第 {reader.line_num} 行附近的引号或分隔符有误。{e}") from e
    if not rows: raise ValueError("没有排班数据。")
    pieces.append(make_segment(previous,rows))
    return Schedule(tuple(pieces),hashlib.sha256(raw).hexdigest(),enc,Path(path))

def read_schedule(path):
    f=Path(path)
    return parse_bytes(f.read_bytes(),f)

if __name__=="__main__":
    import argparse,json
    p=argparse.ArgumentParser(description="只检查排班，不会连接游戏")
    p.add_argument("csv",nargs="?",default=str(Path(__file__).parent/"samples/demo.csv"))
    s=read_schedule(p.parse_args().csv)
    print(json.dumps([seg.summary() for seg in s.segments],ensure_ascii=False,indent=2))
