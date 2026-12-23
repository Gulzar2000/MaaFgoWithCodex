"""Keep the map scheduler's device, progress and battle ownership isolated."""
from PIL import Image
from recovery import Budget, RecoveryContext, FGO_PKG, recover


class MapAdapter:
    def __init__(self, engine):
        self.engine = engine
        self.device = engine.d

    def bbc_status(self):
        self.engine.guard()
        return "idle","",None

    def capture_screen(self):
        import re
        raw = self.device._cmd("shell","dumpsys","activity","activities")
        if not any(FGO_PKG.encode()+b"/" in line and re.search(b"ResumedActivity|topResumedActivity",line)
                   for line in raw.splitlines()):
            return None,None,False
        from adb_viewport import BlankFrame
        try:
            frame = self.device.shot()
        except BlankFrame:
            return None,None,True
        im = Image.fromarray(frame[:,:,::-1])
        return im,im.size,True

    def on_formation_confirm_page(self, im):
        if im is None:
            return False
        import numpy as np
        return self.engine.v.marked(np.asarray(im)[:,:,::-1].copy(),"entry")

    def tap(self,x,y,size):
        self.device.tap(x,y)
        self.wait(1)

    def swipe(self,x,y,u,v,duration,size):
        self.device.swipe((x,y),(u,v),max(150,min(2500,duration)))
        self.wait(1)

    def long_press(self,x,y,duration,size):
        self.swipe(x,y,x,y,duration,size)

    def press_back(self):
        self.device.back()
        self.wait(1)

    def wait(self,seconds):
        if self.engine.cancel.wait(max(1,min(20,seconds))):
            self.engine.check()

    def restart_game(self):
        self.engine.guard()
        self.device._cmd("shell","am","force-stop",FGO_PKG)
        self.engine.guard()
        self.device._cmd("shell","monkey","-p",FGO_PKG,"-c","android.intent.category.LAUNCHER","1")
        self.wait(6)


def return_to_map(engine, event, detail):
    engine.guard()
    if not hasattr(engine,"ai_budget"):
        engine.ai_budget = Budget(engine.c["ai_budget"])
    result = recover(RecoveryContext(mode="schedule",event=event,detail=detail[:200],
        quest_hint=engine.c["ai_quest"].strip(),expect_bbc_running=False,check=engine.check,
        provider=engine.c["ai_provider"],adapter=MapAdapter(engine),log=engine.log,budget=engine.ai_budget,full_access=engine.c["ai_full_access"]))
    if not result.recovered:
        raise RuntimeError(f"原关卡恢复停止 {result.status} · {result.reason}")
    engine.guard()
    engine.form.expect("map")


class LiveWatch(MapAdapter):
    """Only clear an interruption in the same running task. Never restart a batch."""
    def __init__(self,engine):
        from copy import copy
        from watch import Batch
        super().__init__(engine)
        self.device=copy(engine.d)
        self.device.guard=self.bbc_status
        self.batch=Batch()
        self.retries=0
        self.attempts=0

    def bbc_status(self):
        e=self.engine
        e.check()
        s=e.bbc.call("get_status")
        if (not e.bbc.owned or not s.get("device_running") or s.get("task_name")!="FGObattle"
                or (s.get("device_info") or {}).get("serialno")!=self.device.serial):
            raise RuntimeError("原战斗或设备已变化，暂停核对")
        return "running","",None

    def on_formation_confirm_page(self,im):
        return False

    def poll(self,now):
        import observer
        from watch import Batch,difference
        e=self.engine
        im,_,_=self.capture_screen()
        event=self.batch.game(im,now,180)
        if not event: return
        if event=="stalled" and self.retries<2:
            target=observer.retry_target(im)
            if target:
                fresh,_,_=self.capture_screen()
                if (fresh is not None and observer.retry_target(fresh)==target and
                        difference(im.convert("L"),fresh.convert("L"))<2):
                    self.device.tap(*target)
                    self.retries+=1
                    e.log("网络重试已由本地处理。")
                    self.batch=Batch()
                    return
        if self.attempts>=3: raise RuntimeError("本段战斗恢复已达三次，暂停核对")
        self.attempts+=1
        if not hasattr(e,"ai_budget"): e.ai_budget=Budget(e.c["ai_budget"])
        result=recover(RecoveryContext(mode="schedule_live",event=event,quest_hint=e.c["ai_quest"],
            provider=e.c["ai_provider"],check=e.check,adapter=self,log=e.log,budget=e.ai_budget,full_access=e.c["ai_full_access"]))
        if not result.recovered:
            raise RuntimeError(f"战斗恢复停止 {result.status} · {result.reason}")
        self.batch=Batch()
