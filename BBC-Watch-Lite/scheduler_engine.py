"""按 CSV 顺序执行的状态机。待核对状态永远不会自动补刷或跳段。"""
from __future__ import annotations
import hashlib,json,threading,time
from pathlib import Path
from config_store import PROGRESS,DATA,read_json,write_json,binding,sample_path
from csv_schedule import read_schedule
from adb_viewport import ADB
from bbc_client import BBC,check_team
from vision import Vision,BattleObserver
from team_files import describe,runtime_team
from formation_changer import FormationChanger,InventoryFull,Halt
import ember_handler,dreamfire_handler

def progress(path=PROGRESS):
    return read_json(path) if path.exists() else {}

def fingerprint(c,s):
    if c["start_segment"]>len(s.segments): raise ValueError("起始段号超过排班长度。")
    first=c["start_segment"]-1
    record={k:c[k] for k in ("serial","entry","grand","start_segment","apple","direct_edit","host","port","root","resource")}
    record["csv"]=s.digest
    # 同一坐标重新取样可能已是另一个关卡。
    from vision import key_dir
    entry=key_dir(c)/"entry.json"
    if entry.is_file():
        record["entry_sha256"]=hashlib.sha256(entry.read_bytes()).hexdigest()
    duel=key_dir(c)/"duel.json"
    if duel.is_file():
        record["duel_sha256"]=hashlib.sha256(duel.read_bytes()).hexdigest()
    files={}
    mapping=[]
    for seg in s.segments[first:]:
        name=binding(c,seg)
        if not name: raise ValueError(f"第 {seg.key} 局没有绑定 BBC 配队。")
        if name not in files:
            p=check_team(name)
            files[name]=(str(p),hashlib.sha256(p.read_bytes()).hexdigest())
        mapping.append(files[name])
    record["files"]=mapping
    import third_slot
    modes=[c.get("team_modes",{}).get(seg.team,c.get("third","auto")) for seg in s.segments[first:]]
    if any(mode in third_slot.CHOICES for mode in modes) or c.get("team_modes"):
        record["front"]=modes
    if any(third_slot.enabled(dict(c,third=mode),read_json(f)) for f,mode in set(zip((x[0] for x in mapping),modes))):
        record["third"]=hashlib.sha256(third_slot.table(c).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()

def initial(c,s,sig):
    i=c["start_segment"]-1
    return dict(id=sig,csv=s.digest,index=i,key=s.segments[i].key,completed=0,phase="map",changed=False,note="")

def audit(p,seg,value):
    if p["phase"]!="audit": raise Halt("本次进度不需要对账。")
    if type(value)!=int or not p["completed"]<=value<=seg.count:
        raise Halt(f"请填写当前段累计已完成的局数，范围 {p['completed']}～{seg.count}。")
    p.update(completed=value,phase="after" if value==seg.count else "map",note="已人工核对。")

class Engine:
    def __init__(self,c,s,log=print,cancel=None,path=PROGRESS):
        self.c,self.s,self.log,self.path=c,s,log,Path(path)
        self.cancel=cancel or threading.Event()
        self.bbc=BBC(c,log)
        self.p={}

    def save(self,phase,note="",**other):
        self.p.update(phase=phase,note=note,**other)
        write_json(self.path,self.p)
        if note: self.log(note)

    def check(self):
        if self.cancel.is_set(): raise Halt("已请求停止。")
        if self.s.path.is_file() and hashlib.sha256(self.s.path.read_bytes()).hexdigest()!=self.s.digest:
            raise Halt("执行期间排班发生变化，已暂停。")

    def guard(self):
        self.check()
        self.bbc.check_device()

    def verify_config(self):
        if self.s.path.resolve()==sample_path().resolve() or self.s.digest==read_schedule(sample_path()).digest:
            raise Halt("示例只能演练。")
        sig=fingerprint(self.c,self.s)
        state=progress(self.path)
        if state:
            if state["id"]!=sig: raise Halt("排班、设备或配队绑定发生变化。请先核对旧进度，再用“归档进度”另开计划。")
            if state["phase"]=="done": raise Halt("这份排班已完成。若确需重跑，请先归档进度。")
            if not 0<=state["index"]<len(self.s.segments): raise Halt("进度段号无效。")
            seg=self.s.segments[state["index"]]
            if state["key"]!=seg.key or not 0<=state["completed"]<=seg.count: raise Halt("进度数据与本段不符。")
        self.p=state or initial(self.c,self.s,sig)

    def live(self,command="start",value=None,one=True):
        self.verify_config()
        p=self.p
        if p["phase"] in ("running","launching"):
            self.save("audit","上次开战未取得可靠结果。请确认 BBC 已停止，人工核对本段累计局数。")
            return
        seg=self.s.segments[p["index"]]
        if p["phase"] in ("audit","full","dream","return","interrupted","editing"):
            if p["phase"]=="audit" and command=="audit":
                self.bbc.idle()
                audit(p,seg,value)
                self.save(p["phase"],p["note"])
            elif p["phase"]!="audit" and command=="resolved":
                self.bbc.idle()
                if p["phase"]=="dream": self.save("advance","已确认人工处理梦火。")
                elif p["phase"]=="return" or p["completed"]==seg.count: self.save("after")
                else: self.save("map","已确认回到关卡页。")
            else: raise Halt(p["note"] or "请先核对之前的操作并回到原关卡。")
        elif command!="start": raise Halt("当前不需要核对。")
        self.check()
        self.v=Vision(self.c)
        self.d=ADB(self.c,self.guard)
        self.form=FormationChanger(self.c,self.d,self.v,self.log,self.cancel)
        groups=self.s.segments[p["index"]:p["index"]+1] if one else self.s.segments[p["index"]:]
        self.form.preflight(groups)
        for group in groups:
            describe(self.c,group,True)
        if p["phase"]=="map" or not one: self.bbc.prepare()
        self.execute(one)

    def full(self,remaining):
        self.save("full",ember_handler.handle(self.c,remaining))
        if self.c["ember"]!="store": return
        try:
            self.guard()
            ember_handler.process(self.c,self.d,self.guard,self.log)
            if self.c.get("return_steps"):
                ember_handler.back(self.form,self.v,self.c["return_steps"])
                self.save("map" if remaining else "after","已复核原地图。")
                return True
            self.save("full","单张整理结束，请手动返回原关卡，再点已处理继续。剩余 "+str(remaining)+" 局。")
        except Exception as e:
            self.save("full","自动整理已中止。"+str(e)+" 请核实仓库后手动回原关卡，不会自动重试。")

    def execute(self,one=True):
        p=self.p
        cleaned=set()
        def recover(remaining):
            key=(p["index"],remaining)
            if key in cleaned:
                self.save("full","同一进度再次满仓，请人工核对，禁止重复整理。")
                return False
            cleaned.add(key)
            return self.full(remaining)
        try:
            while True:
                self.check()
                i=p["index"]
                seg=self.s.segments[i]
                n=seg.count-p["completed"]
                self.log(f"第 {i+1} 段 · 第 {seg.key} 局 · {seg.team} · 剩余 {n} 局")
                if p["phase"] not in ("map","after","advance"): raise Halt(f"需要先处理 {p['phase']} 状态。")
                if p["phase"]=="map":
                    if n<=0: raise Halt("剩余局数异常。")
                    if fingerprint(self.c,self.s)!=p["id"]: raise Halt("配队文件被修改，请重新核对。")
                    self.guard()
                    self.save("editing","进入关卡，若中断请回到原关卡。")
                    try: self.form.enter()
                    except InventoryFull:
                        if recover(n): continue
                        return
                    if not p["changed"]:
                        self.form.change(seg)
                        self.save("editing",changed=True)
                    else:
                        self.log("已有本段换队记录，不重复换队。")
                    self.form.expect("support")
                    self.guard()
                    if fingerprint(self.c,self.s)!=p["id"]: raise Halt("配队文件被修改，请重新核对。")
                    self.bbc.configure(runtime_team(self.c,seg),n)
                    self.form.expect("support")
                    self.check()
                    self.save("launching","正在请求 BBC 启动。")
                    report=self.bbc.run(n,BattleObserver(self.d,self.v,self.log),self.cancel,
                                        lambda:self.save("running","已确认 BBC 正在战斗，暂停调度器点击。"))
                    if report.count is None or not (0<=report.count<=n):
                        note=ember_handler.handle(self.c,None) if report.full else ""
                        self.save("audit",report.reason+note+" 请回到地图后录入本段累计已完成局数。")
                        return
                    total=p["completed"]+report.count
                    if report.full:
                        p["completed"]=total
                        if recover(seg.count-total): continue
                        return
                    if not report.complete or total!=seg.count:
                        self.save("audit","BBC 提早停止，请核对本段累计已完成局数。",completed=total)
                        return
                    self.save("return","完成数已核对，正在确认关卡页。",completed=total)
                    self.guard()
                    self.form.leave()
                    self.save("after")
                if p["phase"] in ("after","advance"):
                    if p["completed"]!=seg.count: raise Halt("未刷完本段，禁止推进。")
                    self.form.expect("map")
                    if p["phase"]=="after":
                        note=dreamfire_handler.handle(seg,self.c)
                        if note:
                            self.save("dream",note)
                            return
                    if i+1==len(self.s.segments):
                        self.save("done","全部段落已完成。")
                        return
                    self.save("map",f"第 {i+1} 段完成，下一段为第 {i+2} 段。",index=i+1,
                              key=self.s.segments[i+1].key,completed=0,changed=False)
                    if one: return
        except InventoryFull:
            if p["phase"] in ("running","launching"):
                self.save("audit","战斗期间满仓，请人工核对本段累计完成局数。")
            else: self.save("full",ember_handler.handle(self.c,seg.count-p["completed"]))
        except Exception as exc:
            if p["phase"] in ("running","launching"):
                self.save("audit",f"{exc} 请确认 BBC 停止后核对本段累计已完成局数。")
            elif p["phase"] in ("editing","return"):
                self.save("interrupted",f"{exc} 请人工核对队伍，退回原地图。",changed=False)
            raise
        finally:
            if self.bbc.owned:
                try: self.bbc.stop_owned()
                except Exception as exc: self.log(f"未能确认 BBC 停止，请手动检查 BBC。{exc}")

def rehearse(c,s,inject=True):
    """纯内存例子。不会创建实机进度、打开 BBC 或连接 ADB。"""
    if c["start_segment"]>len(s.segments): raise ValueError("起始段超出排班。")
    records=[]
    for i,seg in enumerate(s.segments[c["start_segment"]-1:],c["start_segment"]):
        chunks=[seg.count]
        if inject and seg.count>1:
            chunks=[1,seg.count-1]
            inject=False
        needs,unknown=dreamfire_handler.candidates(seg)
        records.append(dict(no=i,key=seg.key,team=seg.team,requests=[seg.count]+chunks[1:],
            success=chunks,changes=1,tea=seg.tea,dream=needs,unknown=unknown))
    return records
