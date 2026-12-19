"""解析 MaaFgo 自带的目录。唯一身份依据为 ID，拒绝同名回退。"""
from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
from config_store import read_json
from csv_schedule import EMPTY,equip_info,normalized
from vision import match,cut
from adb_viewport import vision
import re,time

X=(41,241,440,654,854,1055)
def servant_box(p): return X[p-1],160,187 if p<6 else 188,276
def equip_box(p): return X[p-1],432,187 if p<6 else 188,128
def slot_centre(p): return X[p-1]+94,298

@dataclass(frozen=True)
class Equip:
    eid:int
    name:str
    mlb:bool

class Catalog:
    def __init__(self,c,v):
        self.v=v
        self.custom=Path(c["root"])/"agent/custom"
        self.items={}
        self.names={}
        self.faces={}
        self.images={}
        for kind in ["servant","equip"]:
            f=self.custom/(kind+"_list.json")
            if not f.is_file(): raise ValueError(f"找不到 {f.name}，请选择含有 agent 子目录的 MaaFgo 根目录。")
            data=read_json(f)[kind+"s"]
            if not isinstance(data,list): raise ValueError(f"{f.name} 格式不符。")
            for obj in data:
                if not str(obj.get("id","")).isdigit(): continue
                ident=int(obj["id"])
                self.items[kind,ident]=obj
                if kind=="equip":
                    self.names.setdefault(normalized(str(obj.get("name",""))),set()).add(ident)
        self.files={}
        for family in ("NarrowFigures","servant_face","ServantFaces"):
            found={}
            for root in v.roots:
                for f in (root/family).glob("f_*.png"): found.setdefault(f.name,f)
            self.files[family]=found

    def equip(self,raw):
        name,mlb=equip_info(raw)
        if not name: return None
        choices=self.names.get(normalized(name),set())
        if name.lstrip("#").isdigit(): choices={int(name.lstrip("#"))}
        if len(choices)!=1 or ("equip",next(iter(choices))) not in self.items:
            raise ValueError(f"礼装「{name}」没有唯一 ID，请核对 equip_list.json。")
        return Equip(next(iter(choices)),name,mlb)

    def servant(self,m):
        item=self.items.get(("servant",int(m.sid)))
        if item is None: raise ValueError(f"第 {m.line} 行，本地库没有从者 ID {m.sid}。不会按名字替代。")
        return item

    def portraits(self,m,list_page=False):
        sid=str(int(m.sid))
        key=sid,list_page
        if key in self.faces: return self.faces[key]
        item=self.servant(m)
        families=("servant_face","ServantFaces") if list_page else ("NarrowFigures",)
        # 只取本行的显式文件，或同一完整 ID 的单个差分位。
        owned=set(x for x in item.get("images",[]) if isinstance(x,str))
        exact=re.compile(r"f_"+re.escape(sid)+r"\dd?\.png",re.I)
        out=[]
        for family in families:
            for name,path in self.files[family].items():
                if name not in owned and not exact.fullmatch(name): continue
                img=self.v.read(path)
                if list_page:
                    if img.shape[:2]==(158,158): out.append(img)
                    elif family=="ServantFaces" and min(img.shape[:2])>=150: out.append(img)
                else: out.append(img)
            if out: break
        if not out: raise ValueError(f"缺少 ID {sid} 的{'列表头像' if list_page else '编队卡面'}。")
        self.faces[key]=out
        return out

    def equip_img(self,e,list_page):
        key=e.eid,list_page
        if key in self.images: return self.images[key]
        item=self.items["equip",e.eid]
        names=[f"f_{e.eid}0.png"]+[f for f in item.get("images",[]) if isinstance(f,str) and Path(f).name==f]
        folder="list" if list_page else "team"
        for f in names:
            im=self.v.find(f"EquipFaces/{folder}/{f}",False)
            if im is not None:
                self.images[key]=im
                return im
        raise ValueError(f"缺少礼装 {e.name}（{e.eid}）的 {folder} 模板。")

    def check(self,m):
        self.portraits(m)
        self.portraits(m,True)
        if m.condition not in EMPTY: raise ValueError(f"第 {m.line} 行有未适配的礼装形象条件「{m.condition}」。")
        if m.form not in EMPTY:
            if (int(m.sid),m.form)!=(800100,"圣骑士"): raise ValueError(f"未适配战斗形象 {m.form}。")
            self.v.require("mash")
        a=None if m.manual_normal else self.equip(m.normal)
        b=self.equip(m.grand)
        if b:
            from profile_cn import GRAND_POINTS
            if self.v.c["grand"] not in ({},GRAND_POINTS): raise ValueError("请清除旧版手动冠位标记。")
        for e in (a,b):
            if e is None: continue
            self.equip_img(e,False)
            self.equip_img(e,True)
            row=self.items["equip",e.eid]
            if not row.get("filter_tag"): raise ValueError(f"缺少礼装「{e.name}」的筛选类别。")
            self.v.find(f'EquipFaces/礼装类别筛选项/{row["filter_tag"]}.png')
            self.v.find(f'整理礼物盒/{row["rarity"]}星未选中.png')
        return a,b

    def face_score(self,im,m,slot):
        return max(match(im,t,servant_box(slot))[0] for t in self.portraits(m))

def benchmark(c,seg,device,v):
    """真实 ADB 截图及当前段五个位置模板用时。没有点击路径。"""
    import statistics
    start=time.perf_counter()
    cat=Catalog(c,v)
    for m in seg.members: cat.portraits(m)
    load_ms=round((time.perf_counter()-start)*1000)
    grabs,matches=[],[]
    for _ in range(5):
        t=time.perf_counter()
        im=device.shot()
        t2=time.perf_counter()
        scores=[round(cat.face_score(im,m,m.slot),3) for m in seg.members]
        grabs.append(round(1000*(t2-t)))
        matches.append(round(1000*(time.perf_counter()-t2),1))
    return dict(load=load_ms,capture=statistics.median(grabs),recognition=statistics.median(matches),scores=scores,
                templates=sum(len(cat.portraits(m)) for m in seg.members))
