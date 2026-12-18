"""本机定点模板。所有区域均在 1280×720 逻辑画布上。"""
from __future__ import annotations
import hashlib, time
from pathlib import Path
from config_store import DATA,resource_root,atomic
from adb_viewport import BlankFrame,vision,encode_png,load_png

def centre(xy):
    return (round(xy[0]*1279),round(xy[1]*719))

def box_at(point,w,h):
    x,y=point
    return max(0,min(1280-w,x-w//2)),max(0,min(720-h,y-h//2)),w,h

def cut(im,box):
    x,y,w,h=box
    return im[y:y+h,x:x+w]

def key_dir(c):
    return DATA/"marks"/hashlib.sha256(c["serial"].strip().encode()).hexdigest()[:16]

def duel_signature(im):
    # 1280×720 冠位战 AP 弹窗，排除当前 AP 与活动倒计时。
    _,np=vision()
    return np.vstack([cut(im,box) for box in (
        (435,99,410,38),(370,258,410,38),(635,538,410,52))])

def save_mark(c,kind,im,xy):
    if kind not in {"route1","route2","route3","route4","route5","entry","duel","loot","full","battle","result","mlb","mlb_team","mash","normal","fixed","extra","empty","remove"}:
        raise ValueError("未知取样类型。")
    if kind in ("normal","fixed","extra"):
        trial={**c["grand"],kind:xy}
        validate_grand(trial,False)
        if kind!="fixed": return
    w,h={"mlb":(20,20),"mlb_team":(20,20),"mash":(95,74),"entry":(130,58),"fixed":(86,68),"empty":(76,44),"remove":(76,38)}.get(kind,(124,42))
    if kind.startswith("route"): w,h=240,76
    box=box_at(centre(xy),w,h)
    crop=cut(im,box)
    if kind=="loot":
        x,y=centre(xy)
        if not (120<=x<=325 and 35<=y<=72):
            raise ValueError("请在战利品页左上角点「获得的战利品」文字。")
        box=(110,35,234,38)
        crop=cut(im,box)
    if kind=="duel":
        x,y=centre(xy)
        if not (778<=x<=901 and 545<=y<=582):
            raise ValueError("请在冠位战 AP 确认弹窗点右侧「任务开始」文字中心。")
        crop=duel_signature(im)
    if float(crop.std(axis=(0,1)).max())<12: raise ValueError("该处颜色太单一。请点击有明显文字或图案的区域。")
    path=key_dir(c)
    if kind in ("mlb","mlb_team"):
        atomic(path/(kind+".png"),encode_png(crop))
    else:
        from config_store import write_json
        import base64
        write_json(path/(kind+".json"),dict(box=box,xy=xy,image=base64.b64encode(encode_png(crop)).decode()))

def validate_grand(points,all_needed=True):
    if all_needed and set(points)!={"normal","extra","fixed"}:
        raise ValueError("请先在冠位弹窗标出普通槽、固定槽和冠位槽。")
    xs=[]
    for name,xy in points.items():
        x,y=centre(xy)
        if not (267+45<=x<1043-45 and 218+35<=y<389-35):
            raise ValueError("标记不在冠位三槽区域，请点卡面中心。")
        if any(abs(x-other)<155 for other in xs):
            raise ValueError("两处标记距离太近，禁止触碰固定槽。")
        xs.append(x)

def match(im,tpl,box=(0,0,1280,720),top=False,threshold=.9):
    cv,np=vision()
    region=cut(im,box)
    h,w=tpl.shape[:2]
    if h>region.shape[0] or w>region.shape[1] or cv.meanStdDev(tpl)[1].max()<4:
        return -1,(0,0)
    values=cv.matchTemplate(region,tpl,cv.TM_CCOEFF_NORMED)
    _,score,_,p=cv.minMaxLoc(values)
    if top and score>=threshold:
        y=int(np.where(values>=threshold)[0][0])
        x=int(values[y].argmax())
        p=(x,y)
        score=float(values[y,x])
    return score,(box[0]+p[0]+w//2,box[1]+p[1]+h//2)

class Vision:
    def __init__(self,c):
        import base64
        from config_store import read_json
        self.c=c
        base=resource_root(c)
        self.roots=[base/n/"image" for n in ("cn","base")]
        self.marks={}
        self.cache={}
        self.resolved={}
        path=key_dir(c)
        for kind in ("route1","route2","route3","route4","route5","entry","duel","loot","battle","result","full","fixed","empty","remove","mash"):
            p=path/(kind+".json")
            if p.is_file():
                d=read_json(p)
                self.marks[kind]=(d["xy"],d["box"],load_png(base64.b64decode(d["image"])))
        self.mlb_team=self.read(path/"mlb_team.png") if (path/"mlb_team.png").is_file() else None
        self.mlb=self.read(path/"mlb.png") if (path/"mlb.png").is_file() else None

    def read(self,path):
        path=Path(path)
        if path not in self.cache: self.cache[path]=load_png(path.read_bytes())
        return self.cache[path]

    def find(self,rel,required=True):
        if rel in self.resolved: return self.resolved[rel]
        for root in self.roots:
            path=root/rel
            if path.is_file():
                self.resolved[rel]=self.read(path)
                return self.resolved[rel]
        if required: raise ValueError(f"缺少图库模板 {rel}，请检查 MaaFgo 根目录或 resource。")
        return None

    def locate(self,im,rel,roi=(0,0,1280,720),threshold=.87,top=False):
        t=self.find(rel,False)
        if t is None: return None
        score,pos=match(im,t,roi,top,threshold)
        return pos if score>=threshold else None

    def marked(self,im,kind):
        if kind=="full":
            from ember_handler import overflow
            if overflow(im): return True
        if kind not in self.marks: return False
        xy,box,t=self.marks[kind]
        if kind=="duel":
            cv,np=vision()
            sample=duel_signature(im)
            if sample.shape!=t.shape: return False
            diff=cv.absdiff(sample,t)
            return diff.mean()<5 and np.count_nonzero(diff.max(axis=2)>65)<=22
        x,y,w,h=box
        x0=max(x-6,0)
        y0=max(y-6,0)
        return match(im,t,(x0,y0,min(1280,x+w+6)-x0,min(720,y+h+6)-y0))[0]>=.92

    def require(self,key,xy=None):
        if key not in self.marks or (xy is not None and list(self.marks[key][0])!=list(xy)):
            raise ValueError(f"请先为当前 ADB 设备截图并设置「{dict(entry='进本取样点',mash='玛修圣骑士卡面',fixed='固定羁绊槽',full='满仓提示',empty='空礼装槽',remove='卸下按钮').get(key,key)}」。")

class BattleObserver:
    """BBC 拥有控制权时只截图。战斗、结算各两帧且次序正确，才记一局。"""
    def __init__(self,device,view,log):
        self.device,self.view,self.log=device,view,log
        self.enabled="result" in view.marks and "battle" in view.marks
        self.count=0
        self.armed=False
        self.history=""
        self.hits=0

    def observe(self):
        try:
            im=self.device.shot()
        except BlankFrame:
            self.history=""
            self.hits=0
            return
        b=self.view.marked(im,"battle")
        r=self.view.marked(im,"result")
        if b and r: raise RuntimeError("战斗与结算特征同时出现，请重新取样。")
        state="b" if b else "r" if r else ""
        self.hits=self.hits+1 if state==self.history else 1
        self.history=state
        if self.hits<2: return
        if b: self.armed=True
        if r and self.armed:
            self.count+=1
            self.armed=False
            self.log(f"本批次已核对 {self.count} 次战斗与结算画面。")

    def full(self):
        if not self.view.marked(self.device.shot(),"full"): return False
        time.sleep(.35)
        return self.view.marked(self.device.shot(),"full")
