"""按 CSV 顺序执行的状态机。待核对状态永远不会自动补刷或跳段。"""
from __future__ import annotations
import hashlib,json,threading,time
from pathlib import Path
from config_store import PROGRESS,DATA,read_json,write_json,binding,sample_path
from csv_schedule import read_schedule
from adb_viewport import ADB
from battle_session import BBC,check_team
from vision import Vision,BattleObserver
from team_files import describe,runtime_team
from formation_changer import FormationChanger,InventoryFull,Halt
import ember_handler,items
import live_log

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
    import team_files
    modes=[c.get("team_modes",{}).get(seg.team,c.get("third","auto")) for seg in s.segments[first:]]
    if any(mode in team_files.CHOICES for mode in modes) or c.get("team_modes"):
        record["front"]=modes
    if any(team_files.enabled(dict(c,third=mode),read_json(f)) for f,mode in set(zip((x[0] for x in mapping),modes))):
        record["third"]=hashlib.sha256(team_files.table(c).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()

def initial(c,s,sig):
    i=c["start_segment"]-1
    return dict(id=sig,csv=s.digest,index=i,key=s.segments[i].key,completed=0,phase="map",changed=False,note="")

def audit(p,seg,value):
    if p["phase"]!="audit": raise Halt("本次进度不需要对账。")
    if type(value)!=int or not p["completed"]<=value<=seg.count:
        raise Halt(f"请填写当前段累计已完成的局数，范围 {p['completed']}～{seg.count}。")
    p.update(completed=value,phase="after" if value==seg.count else "map",note="已人工核对。")

# 两种编队方式共享段推进。只有明确完成才能移动到下一段。
from enum import Enum, auto

class Step(Enum):
    NEXT = auto()
    REENTER = auto()
    PAUSE = auto()

def dispatch(segments, start, execute, check, *, one=False):
    if not 0 <= start < len(segments):
        raise ValueError("起始段不在计划内。")
    index=start
    while index < len(segments):
        check()
        decision=execute(index, segments[index])
        if decision is Step.PAUSE:
            return
        if decision is Step.REENTER:
            continue
        if decision is not Step.NEXT:
            raise RuntimeError("调度结果不明，未推进。")
        if one:
            return
        index+=1

class Engine:
    def __init__(self,c,s,log=print,cancel=None,path=PROGRESS):
        self.c,self.s,self.log,self.path=c,s,log,Path(path)
        self.cancel=cancel or threading.Event()
        self.bbc=BBC(c,log)
        self.p={}

    def save(self,phase,note="",**other):
        self.p.update(phase=phase,note=note,**other)
        write_json(self.path,self.p)
        panel=live_log.current()
        if panel:
            if phase=='return': panel.complete()
            if note: panel.show(note.split('，')[0],note,error=phase in ('audit','interrupted'))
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
        # 同一个桌面只能由一个进程控制，GUI 会长驻，结束时必须释放句柄。
        import bbc
        handle=bbc.lock()
        try:
            self._live(command,value,one)
        finally:
            bbc.k.CloseHandle(bbc.w.HANDLE(handle))

    def _live(self,command,value,one):
        if self.c.get("ai_recover"):
            from config_store import FROZEN,ZIPPED
            if FROZEN or ZIPPED: raise Halt("自动恢复需要 BBC-Watch 源码版。")
            if not self.c["ai_quest"].strip(): raise Halt("请填写需要找回的关卡全名和难度。")
            from recovery import find_ai_exe
            find_ai_exe(self.c["ai_provider"])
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
        with live_log.window('多策略排班',sum(seg.count for seg in self.s.segments)) as panel:
            self.execute(one)
            panel.finish(self.p['phase']=='done' or (one and self.p['phase']=='map'),self.p.get('note',''))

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
        recovered=set()
        def restore(event,reason):
            key=(p["index"],p["completed"],event)
            if not self.c.get("ai_recover") or key in recovered:
                return False
            recovered.add(key)
            from schedule_recovery import return_to_map
            return_to_map(self,event,reason)
            return True
        def recover(remaining):
            key=(p["index"],remaining)
            if key in cleaned:
                self.save("full","同一进度再次满仓，请人工核对，禁止重复整理。")
                return False
            cleaned.add(key)
            return self.full(remaining)
        def run_segment(i,seg):
            if i!=p["index"]:
                raise Halt("段号与进度不一致。")
            n=seg.count-p["completed"]
            panel=live_log.current()
            if panel:
                panel.begin(f'第 {i+1} / {len(self.s.segments)} 段',sum(x.count for x in self.s.segments[:i+1]),n)
            self.log(f"第 {i+1} 段 · 第 {seg.key} 局 · {seg.team} · 剩余 {n} 局")
            if p["phase"] not in ("map","after","advance"): raise Halt(f"需要先处理 {p['phase']} 状态。")
            if p["phase"]=="map":
                if n<=0: raise Halt("剩余局数异常。")
                if fingerprint(self.c,self.s)!=p["id"]: raise Halt("配队文件被修改，请重新核对。")
                self.guard()
                self.save("editing","进入关卡，若中断请回到原关卡。")
                try: self.form.enter()
                except InventoryFull:
                    if recover(n): return Step.REENTER
                    return Step.PAUSE
                except (RuntimeError,OSError) as exc:
                    if not restore("enter_failed",str(exc)): raise
                    self.save("map","已回到原关卡。")
                    return Step.REENTER
                try:
                    if not p["changed"]:
                        self.form.change(seg)
                        self.save("editing",changed=True)
                    else:
                        self.log("已有本段换队记录，不重复换队。")
                    self.form.expect("support")
                except InventoryFull: raise
                except (RuntimeError,OSError) as exc:
                    if not restore("form_failed",str(exc)): raise
                    self.save("map","重新执行本段编队。",changed=False)
                    return Step.REENTER
                self.guard()
                if fingerprint(self.c,self.s)!=p["id"]: raise Halt("配队文件被修改，请重新核对。")
                self.bbc.configure(runtime_team(self.c,seg),n)
                self.form.expect("support")
                self.check()
                self.save("launching","正在请求 BBC 启动。")
                observer=BattleObserver(self.d,self.v,self.log)
                if self.c.get("ai_recover"):
                    from schedule_recovery import LiveWatch
                    observer.live_watch=LiveWatch(self)
                report=self.bbc.run(n,observer,self.cancel,
                                    lambda:self.save("running","已确认 BBC 正在战斗，暂停调度器点击。"))
                if report.count is None or not (0<=report.count<=n):
                    note=ember_handler.handle(self.c,None) if report.full else ""
                    self.save("audit",report.reason+note+" 请回到地图后录入本段累计已完成局数。")
                    return Step.PAUSE
                total=p["completed"]+report.count
                if report.full:
                    p["completed"]=total
                    if recover(seg.count-total): return Step.REENTER
                    return Step.PAUSE
                if not report.complete or total!=seg.count:
                    self.save("audit","BBC 提早停止，请核对本段累计已完成局数。",completed=total)
                    if total<seg.count and restore("early_stop",report.reason):
                        self.save("map","完成数已核对，续跑本段剩余局数。")
                        return Step.REENTER
                    return Step.PAUSE
                self.save("return","完成数已核对，正在确认关卡页。",completed=total)
                self.guard()
                try: self.form.leave()
                except InventoryFull: raise
                except (RuntimeError,OSError) as exc:
                    if not restore("leave_failed",str(exc)): raise
                self.save("after")
            if p["phase"] in ("after","advance"):
                if p["completed"]!=seg.count: raise Halt("未刷完本段，禁止推进。")
                self.form.expect("map")
                if p["phase"]=="after":
                    note=items.dream_notice(seg,self.c)
                    if note:
                        self.save("dream",note)
                        return Step.PAUSE
                if i+1==len(self.s.segments):
                    self.save("done","全部段落已完成。")
                    return Step.PAUSE
                self.save("map",f"第 {i+1} 段完成，下一段为第 {i+2} 段。",index=i+1,
                          key=self.s.segments[i+1].key,completed=0,changed=False)
                return Step.NEXT
        try:
            dispatch(self.s.segments,p["index"],run_segment,self.check,one=one)
        except InventoryFull:
            if p["phase"] in ("running","launching"):
                self.save("audit","战斗期间满仓，请人工核对本段累计完成局数。")
            else: self.save("full",ember_handler.handle(self.c,self.s.segments[p["index"]].count-p["completed"]))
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
        needs,unknown=items.candidates(seg)
        records.append(dict(no=i,key=seg.key,team=seg.team,requests=[seg.count]+chunks[1:],
            success=chunks,changes=1,tea=seg.tea,dream=needs,unknown=unknown))
    return records


def validate_start(c,s,one,allow_sale,mlb_checked):
    if c["host"].strip() not in ("127.0.0.1","localhost","::1"):
        raise ValueError("仅支持连接本机 BBC。")
    if s.digest==read_schedule(sample_path()).digest:
        raise Halt("示例只能演练。")
    if c["ember"]=="store":
        import ember_handler
        ember_handler.files(c)
        if c["return_steps"]:
            view=Vision(c)
            for i in range(1,c["return_steps"]+1):
                if "route"+str(i) not in view.marks: raise ValueError(f"请先取样满仓回程第 {i} 步。")
        if c["storage"]=="sell" and (c["stars"]!=[4] or allow_sale is not True):
            raise ValueError("请确认仅变还四星种火，或将保管室满改为暂停。")
    saved=progress()
    first=saved["index"] if saved.get("csv")==s.digest else c["start_segment"]-1
    for seg in s.segments[first:first+1 if one else None]:
        if describe(c,seg,True).get("limit_notice") and not mlb_checked:
            raise ValueError("请在 BBC 中核对助战满破筛选，再勾选已核对。")

def command_line(argv):
    """命令行复用桌面设置、策略校验和同一个进度文件。"""
    import argparse
    from config_store import load,resolve_csv
    parser=argparse.ArgumentParser(prog="rotation.cmd schedule")
    parser.add_argument("action",choices=("status","preview","check","start","audit","resolved"))
    parser.add_argument("--all",action="store_true",help="连续执行所有剩余段，默认仅一段")
    parser.add_argument("--completed",type=int,help="本段累计已完成局数，仅对账时使用")
    parser.add_argument("--csv",type=Path,help="仅用于离线预览或检查")
    args=parser.parse_args(argv)
    if args.action=="status":
        print(json.dumps(progress(),ensure_ascii=False))
        return
    if args.csv and args.action not in ("preview","check"):
        parser.error("实机只能使用已在桌面保存的排班。")
    if (args.action=="audit")!=(args.completed is not None):
        parser.error("audit 需要 --completed，其他操作禁止填写。")
    c=load()
    schedule=read_schedule(args.csv or resolve_csv(c))
    one=not args.all
    if args.action=="preview":
        from gui.report import summary
        print(json.dumps(summary(schedule),ensure_ascii=False))
        return
    if args.action=="check":
        from readiness import review
        rows=review(c,schedule,one)
        for name,ok,detail,_ in rows:
            print(name,"通过" if ok else "未通过",detail)
        if not rows or not all(row[1] for row in rows): raise SystemExit(2)
        return
    engine=Engine(c,schedule)
    engine.verify_config()
    start=engine.p["index"]
    print(schedule.path, c["serial"],"第",start+1,"段", "仅本段" if one else "至末段",
          "苹果",c["apple"],"满仓",c["ember"],"当前进度",engine.p)
    sale=c["ember"]=="store" and c["storage"]=="sell"
    permitted=sale and input("保管室满时允许单张四星种火变还，不可撤销。输入 SELL4 > ")=="SELL4"
    validate_start(c,schedule,one,permitted,True)
    if input("核对关卡、配队、助战满破与苹果设置，确认开战输入 START > ")!="START":
        raise SystemExit("已取消")
    engine.live(args.action,args.completed,one)
    print(json.dumps(engine.p,ensure_ascii=False))
    if engine.p.get("phase") not in ("done","map"): raise SystemExit(2)
