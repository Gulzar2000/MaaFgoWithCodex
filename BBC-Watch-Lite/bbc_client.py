"""MaaFgo v2.0.52 的 BBChannel TCP 客户端。无无条件重试的写操作。"""
from __future__ import annotations
from dataclasses import dataclass
import json, re, socket, struct, subprocess, time
from pathlib import Path
from adb_viewport import endpoint

class BBCError(RuntimeError): pass

def read_exact(s,n):
    chunks=bytearray()
    while len(chunks)<n:
        data=s.recv(n-len(chunks))
        if not data: raise BBCError("BBC 在回包时断开，不能确定上条命令是否已执行。")
        chunks.extend(data)
    return bytes(chunks)

def request(host,port,cmd,args=None,timeout=6):
    wire=json.dumps({"cmd":cmd,"args":args or {}},ensure_ascii=False,allow_nan=False).encode()
    if not 0<len(wire)<=65535: raise BBCError("BBC 请求长度越界。")
    with socket.create_connection((host,port),timeout=timeout) as s:
        s.sendall(struct.pack(">I",len(wire))+wire)
        size=struct.unpack(">I",read_exact(s,4))[0]
        if not 0<size<=4_194_304: raise BBCError("响应长度异常。请检查 BBC 端口。")
        response=json.loads(read_exact(s,size).decode("utf-8"))
    if not isinstance(response,dict) or response.get("success") is not True:
        reason=response.get("error","未返回成功标记") if isinstance(response,dict) else "响应格式有误"
        raise BBCError(f"BBC {cmd} 失败。{reason}")
    return response

def bbc_path(c):
    if c["bbc_exe"]:
        path=Path(c["bbc_exe"])
        if path.is_file() and path.suffix.lower()==".exe": return path.resolve()
        raise ValueError("所选 BBC 启动程序无效。")
    if not c["bbc_dir"]: raise ValueError("请先选择 BBC 目录，或手动打开 BBC。")
    root=Path(c["bbc_dir"])
    for parent in (root,root/"dist/BBchannel64",root/"dist/BBchannel"):
        for name in ("BBchannel64.exe","BBchannel.exe"):
            if (parent/name).is_file(): return (parent/name).resolve()
    raise ValueError("没有在 BBC 目录内找到启动程序，请直接选择 BBC 的 exe。")

def check_team(file):
    p=Path(file)
    if p.suffix.lower()!=".json" or not p.is_file(): raise ValueError(f"找不到 BBC 配队 JSON「{file}」。")
    try: obj=json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeError,ValueError) as e: raise ValueError(f"{p.name} 应为无 BOM 的 UTF-8 JSON。") from e
    if not isinstance(obj,dict) or not obj: raise ValueError(f"{p.name} 不是有效的配队对象。")
    if isinstance(obj.get("team"),dict) and "onFieldSvts" in obj["team"]:
        raise ValueError(f"{p.name} 是 Chaldea 格式，请使用 BBC 配队。")
    if not all(str(obj.get(f"servant_{k}_name") or "").strip() for k in range(3)):
        raise ValueError(f"{p.name} 的 BBC 前三位不能为空。")
    if type(obj.get("assistIdx")) is not int or obj["assistIdx"] not in (0,1,2):
        raise ValueError(f"{p.name} 的助战位置不明确，请确认 BBC 在前排第 1～3 位指定了助战。")
    return p.resolve()

@dataclass
class Report:
    count:int|None
    full:bool
    reason:str
    complete:bool=False

def inventory(text):
    return bool(re.search(r"(?:种火|从者|英灵|持有数|仓库|背包).{0,14}(?:已满|满仓|上限|爆仓|容量不足)|(?:满仓|爆仓)",text))

def parse_report(messages,expected,observed=0,screen_full=False):
    """设置次数只作下发校验。仅接受本次明确计数，截图只用于交叉核对。"""
    full=screen_full
    counts=set()
    errors=[]
    for p in messages:
        title=str(p.get("title",""))
        text=str(p.get("message","")).strip()
        normalized=re.sub(r"\s+","",text).replace("！","!")
        if (title.strip().rstrip("！!")=="脚本停止" and
            re.fullmatch(r"页面[0-9]+任务结束!已完成设定次数(?:脚本|刷本)任务!",normalized) and
            p.get("type") in ("showwarning","showinfo")):
            # 该消息只在已见本次 FGObattle 运行且随后稳定停止时使用。
            counts.add(expected)
        if inventory(title+" "+text):
            full=True
        elif p.get("type") in ("showerror","askyesno","askokcancel","askretrycancel") or re.search(
                r"崩溃|失败|闪退|异常|错误|取消|手动|助战排序|连接中断|找不到|其他任务|不足|网络|中止",title+text):
            errors.append((title+" "+text)[:160])
        if "脚本停止" in title or "完成" in title or inventory(title+text):
            for line in text.splitlines():
                hit=re.fullmatch(r"(?:本次(?:战斗|刷本|共)?|此次)(?:已|共)?(?:成功)?完成[：:\s]*(\d+)\s*(?:局|次|场)(?:战斗|刷本)?[。！! ]*",line.strip())
                if hit: counts.add(int(hit.group(1)))
    # 截图采样可能错过短暂结算，不能据此推算满仓后还要刷几局。
    if observed and not counts:
        return Report(None,full,f"只观察到 {observed} 次结算，缺少 BBC 完成数。")
    if observed: counts.add(observed)
    if len(counts)!=1 or max(counts)>expected or errors:
        return Report(None,full,"，".join(errors) or "没有可靠的本次完成数，或者截图和弹窗计数不一致。")
    n=counts.pop()
    return Report(n,full,"实收计数已核对。",n==expected and not full)

class BBC:
    def __init__(self,c,log=print):
        self.c=c
        self.log=log
        self.host=c["host"].strip()
        self.port=c["port"]
        self.owned=False

    def call(self,cmd,**args):
        return request(self.host,self.port,cmd,args,25 if cmd=="connect_adb" else 6)

    def idle(self):
        s=self.call("get_status")
        if s.get("ready") is not True or s.get("device_running") is not False:
            raise BBCError("BBC 未就绪或仍在运行，调度器不会点击游戏。")
        ui=self.call("get_ui_status")
        if (ui.get("device_running") is not False or ui.get("start_status")=="scheduled" or
            ui.get("start_dialogs") or ui.get("setting_on") or ui.get("battle_running")):
            raise BBCError("BBC 有待处理任务、编辑或启动窗口，请先处理。")
        if s.get("popup_queue_size") and self.popups(): raise BBCError("请先处理 BBC 弹窗。")
        return s

    def popups(self):
        p=self.call("get_popups").get("popups")
        if not isinstance(p,list) or not all(isinstance(v,dict) for v in p): raise BBCError("BBC 弹窗格式无效。")
        return p

    def prepare(self):
        if self.host not in ("127.0.0.1","localhost","::1"): raise BBCError("实机模式要求 BBC 与调度器运行在同一台电脑上。")
        address=endpoint(self.c["serial"].strip())
        try: self.call("get_status")
        except ConnectionRefusedError:
            path=bbc_path(self.c)
            self.log("启动指定的 BBC，等待 TCP 就绪。")
            subprocess.Popen([str(path)],cwd=str(path.parent))
        until=time.monotonic()+40
        while time.monotonic()<until:
            try:
                if self.call("get_status").get("ready") is True: break
            except ConnectionRefusedError: pass
            time.sleep(.6)
        else: raise BBCError("BBC 未就绪，请检查本地 TCP 补丁及端口。")
        self.idle()
        self.call("connect_adb",ip=address)
        self.check_device()

    def check_device(self):
        s=self.idle()
        if s.get("device_available") is not True: raise BBCError("BBC 没有连接可用设备。")
        serial=str(s.get("device_info",{}).get("serialno",""))
        if self.c["serial"].strip()!=serial: raise BBCError(f"BBC 设备序列号「{serial}」与选定 ADB 不一致。")

    def configure(self,file,n):
        if type(n)!=int or n<=0: raise ValueError("刷本次数必须大于 0。")
        self.check_device()
        path=check_team(file)
        self.call("load_config",filename=str(path))
        if self.c["apple"]!="keep":
            r=self.call("set_apple_type",apple_type=self.c["apple"])
            if r.get("warning") or r.get("apple_type")!=self.c["apple"]: raise BBCError("苹果设置未能确认。")
        self.call("set_run_times",times=n)
        self.check_device()
        ui=self.call("get_ui_status")
        if ui.get("servant_slots")!=[True,True,True]: raise BBCError("BBC 前三位有空位，停止。")
        if int(self.call("get_status").get("battle_settings",{}).get("run_times",-1))!=n:
            raise BBCError("BBC 回读刷本次数不一致。")
        if self.popups(): raise BBCError("载入配队后出现提示，禁止自动确认。")
        self.log(f"已回读 BBC 配队设置的 {n} 局。文件 {path.name}")

    def stop_owned(self):
        if self.owned:
            status=self.call("get_ui_status")
            if status.get("device_running") and status.get("task_name")!="FGObattle":
                raise BBCError("BBC 已切换到其他任务，未执行停止。")
            self.call("stop_battle")
            self.owned=False

    def run(self,n,observer,cancel,started):
        # 一次调用只发送一次 start_battle，掉线时必须人工对账。
        self.check_device()
        self.owned=True
        r=self.call("start_battle")
        if r.get("start_method")=="already_running":
            self.owned=False
            raise BBCError("BBC 已有战斗，不接管该战斗。")
        start=time.monotonic()
        end=start+60*self.c["max_minutes"]
        began=False
        halted=None
        seen={}
        now=0
        last_capture=-10
        while time.monotonic()<end:
            if cancel.is_set(): raise BBCError("用户停止，需核对局数。")
            s=self.call("get_status")
            if s.get("ready") is not True or s.get("device_available") is not True or type(s.get("device_running"))!=bool:
                raise BBCError("BBC 状态不明或已断开，暂停对账。")
            if str(s.get("device_info",{}).get("serialno",""))!=self.c["serial"].strip():
                raise BBCError("BBC 设备发生变化。")
            now=time.monotonic()
            for p in self.popups():
                key=p.get("id")
                if key not in seen:
                    if began or (s["device_running"] and s.get("task_name")=="FGObattle"):
                        seen[key]=p
                    elif "脚本停止" in str(p.get("title","")):
                        raise BBCError("尚未确认本次开战即收到停机信号，请核对。")
                    self.log("BBC 提示 "+str(p.get("title",""))+" "+str(p.get("message",""))[:160])
                    if p.get("type","").startswith("ask"):
                        raise BBCError("BBC 正等待选择，不能代为同意，已暂停。")
            if s["device_running"]:
                if s.get("task_name")!="FGObattle": raise BBCError("检测到非战斗任务。")
                if not began: started()
                began=True
                halted=None
                if now-last_capture>1.6 and observer.enabled:
                    observer.observe()
                    last_capture=now
                    if observer.count>n: raise BBCError("结算计数超出计划。")
            elif began:
                if halted is None: halted=now
                if now-halted>=1.5:
                    self.owned=False
                    self.check_device()
                    return parse_report(seen.values(),n,observer.count,observer.full())
            else:
                ui=self.call("get_ui_status")
                if ui.get("start_status")=="failed" or now-start>60:
                    raise BBCError("未观察到 BBC 实际开战，请检查确认窗。"+str(ui.get("start_error","")))
            cancel.wait(.27)
        raise BBCError("达到本批次等待上限，请人工核对。")
