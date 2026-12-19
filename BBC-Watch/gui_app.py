"""BBC-Watch 局域外不可达的本机面板。CLI 及 EXE 共用入口。"""
from __future__ import annotations
import sys,os
from pathlib import Path
# 兼容嵌入式 Python 的 ._pth 隔离模式。
if __name__=="__main__" and not getattr(sys,"frozen",False):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
import base64, collections, json, secrets, threading, time, webbrowser, subprocess
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from config_store import DATA,PROGRESS,VERSION,asset,load,save,validate,resolve_csv,sample_path
from csv_schedule import read_schedule
from gui.report import summary,offline
from scheduler import Engine,progress,rehearse,validate_start
from adb_viewport import ADB, encode_png
from vision import Vision,save_mark,validate_grand
from catalog import benchmark,Catalog
from team_files import describe,export,inspect_team
from battle_session import BBC
from formation_changer import FormationChanger,support_page,support_target
from profile_cn import identify,list_type
from gui import desktop_window as desktop,route_job

def pick(kind):
    if os.name!="nt": raise ValueError("本机文件窗口仅用于 Windows。也可直接输入完整路径。")
    options={"csv":"CSV (*.csv)|*.csv","json":"JSON (*.json)|*.json","exe":"EXE (*.exe)|*.exe","folder":""}
    option=options[kind]
    ps="[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);Add-Type -AssemblyName System.Windows.Forms;"
    if kind=="folder":
        ps+="$d=New-Object System.Windows.Forms.FolderBrowserDialog;$d.ShowNewFolderButton=$false;"
        attr="SelectedPath"
    else:
        ps+="$d=New-Object System.Windows.Forms.OpenFileDialog;$d.Filter='"+option+"';"
        attr="FileName"
    ps+="$f=New-Object System.Windows.Forms.Form;$f.TopMost=$true;if($d.ShowDialog($f) -eq 'OK'){[Console]::Write($d."+attr+")};$f.Dispose()"
    p=subprocess.run(["powershell.exe","-NoProfile","-STA","-NonInteractive","-Command",ps],
        timeout=240,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode: raise ValueError("Windows 选择窗口没有打开，请直接粘贴文件的完整路径。")
    return p.stdout.decode("utf-8-sig")

class App:
    def __init__(self):
        self.guard=threading.Lock()
        self.log_lock=threading.Lock()
        self.logs=collections.deque(maxlen=250)
        self.cancel=threading.Event()
        self.busy=False
        self.window=None
        self.closing=False
        self.dialog_lock=threading.Lock()
        self.im=None
        self.last=None
        self.preview=""
        self.route_preview=None
        self.report=b""
        self.token=secrets.token_hex(24)
        self.log("只读检查已就绪。列表缩放和实机联调需要单独确认。")

    def log(self,text):
        msg=time.strftime("%H:%M:%S")+"  "+str(text)
        with self.log_lock: self.logs.append(msg)
        try:
            with (DATA/"run.log").open("a",encoding="utf8") as f: print(msg,file=f)
        except OSError: pass

    def status(self):
        with self.log_lock: logs=list(self.logs)
        return dict(log=logs,busy=self.busy,progress=progress())

    def system_dialog(self,text,title,level):
        if not desktop.WINDOWS:return None
        with self.dialog_lock:
            owner=self.window.hwnd if self.window and level=="confirm" else None
            return desktop.dialog(text,title,level,owner)

    def work(self,c,s,command,value,one):
        engine=None
        error=""
        try:
            engine=Engine(c,s,self.log,self.cancel)
            engine.live(command,value,one)
        except Exception as exc:
            error=str(exc) or type(exc).__name__
            self.log(f"已暂停。{error}")
        finally:
            state=engine.p.copy() if engine is not None else {}
            cancelled=self.cancel.is_set()
            self.busy=False
        if c["desktop_alerts"]:
            notice=desktop.result_notice(state,one,error,cancelled)
            if notice:
                level,title,text=notice
                try:self.system_dialog(text,title,level)
                except Exception as exc:self.log("系统提醒未能显示。"+str(exc))

    def route_work(self,c,job):
        error=""
        try:
            route_job.run(c,job,self.cancel,self.log)
        except Exception as exc:
            error=str(exc)
            self.log(error)
        finally:
            self.busy=False
        if error and c["desktop_alerts"] and not self.cancel.is_set():
            try: self.system_dialog(error,"路线轮换暂停","warning")
            except Exception as exc: self.log("系统提醒未能显示。"+str(exc))

    def archive_progress(self):
        if PROGRESS.exists():
            if progress().get("phase") in ("running","launching","audit"): raise ValueError("请先核对战斗计数。")
            PROGRESS.replace(DATA/("progress_"+str(time.time_ns())+".json"))
            self.log("旧进度已归档，下一次运行从指定段开始。")
        return {}

    def handle(self,d):
        op=d.get("op")
        if op=="status": return self.status()
        if op=="stop":
            self.cancel.set()
            self.log("收到停止请求，请等待当前调用结束并查看 BBC。")
            return {}
        if op=="init":
            return dict(routes=route_job.routes(),c=load(),data=str(DATA),version=VERSION,desktop=bool(self.window and self.window.ready),system=desktop.WINDOWS)
        if op in ("dialog_test","confirm","warn"):
            if op=="dialog_test":
                text="系统弹窗正常。\n这次仅测试提醒，没有操作游戏或启动 BBC。"
                shown=self.system_dialog(text,"提醒测试","info")
                return dict(msg="测试弹窗已关闭。" if shown else "当前环境没有 Windows 系统弹窗。")
            text=d.get("text")
            if not isinstance(text,str) or not 1<=len(text)<=2000: raise ValueError("提示内容长度不正确。")
            yes=self.system_dialog(text,"请确认" if op=="confirm" else "需要核对",
                                   "confirm" if op=="confirm" else "warning")
            return dict(accepted=yes)
        if op=="exit" and self.window:
            if self.busy: raise ValueError("执行中，请先停止。")
            self.window.request_close()
            return dict(pending=True)
        if op=="pick": return dict(path=pick(d["kind"]))
        with self.guard:
            if self.closing: raise ValueError("窗口正在退出。")
            if self.busy: raise ValueError("执行中，请先停止。")
            if op=="exit":
                threading.Thread(target=self.server.shutdown,daemon=True).start()
                return {}
            if op=="archive":
                import bbc
                handle=bbc.lock()
                try:
                    return self.archive_progress()
                finally:
                    bbc.k.CloseHandle(bbc.w.HANDLE(handle))
            c=validate(d["c"])
            if op in ("route_preview","route_start"):
                options=d.get("options")
                job=route_job.prepare(c,options)
                if op=="route_preview":
                    self.route_preview=job["token"]
                    return job
                if not self.route_preview or self.route_preview!=job["token"]:
                    raise ValueError("请先预览当前参数，确认计划后再执行。")
                route_job.authorize(c,options,job,d)
                if progress().get("phase") not in (None,"done"):
                    raise ValueError("多策略排班仍有未结束的进度，请先核对。")
                self.cancel.clear()
                self.busy=True
                self.route_preview=None
                threading.Thread(target=self.route_work,args=(c,job),daemon=False).start()
                return dict(msg="已提交路线轮换。停止请求会在安全边界生效，不会强杀 BBC。")
            if op=="inspect_team":
                return dict(msg=inspect_team(d.get("file","")))
            if op=="save":
                save(c)
                return dict(msg="已保存设置。")
            if op=="sample": c.update(csv=str(sample_path()),latest=False,start_segment=1)
            if op=="bbc":
                s=BBC(c).idle()
                return dict(msg="BBC 空闲。设备"+("已连接" if s.get("device_available") else "未连接")+"。没有下发战斗命令。")
            if op=="devices":
                from adb_viewport import connected_devices
                return connected_devices(c)
            if op=="zoom":
                if d.get("permit")!="仅切换缩放": raise ValueError("需要确认当前位于列表页。")
                bbc=BBC(c)
                def idle():
                    try: bbc.idle()
                    except ConnectionRefusedError: pass
                idle()
                device=ADB(c,idle)
                view=Vision(c)
                form=FormationChanger(c,device,view,self.log)
                _,kind=form.wait(list_type,"队员选择页或礼装选择页",5)
                form.normalize_zoom(kind=="servant")
                im,found=form.wait(list_type,"缩放后列表页",5)
                if kind!=found: raise ValueError("当前列表类型变化，请检查。")
                return dict(msg=identify(im)+"已切到本地 MaaFgo 的目标档位。没有选卡。")
            if op=="shot":
                device=ADB(c)
                self.im=device.shot()
                self.last=(c["serial"],secrets.token_hex(8))
                page=identify(self.im)
                point=None
                if page.startswith(("未识别","助战选择页")):
                    v=Vision(c)
                    if support_page(self.im,v):
                        point=support_target(self.im,v)
                        page="助战选择页 · "+(f"首行头像点击位置 {point}，未点击" if point else "未定位首行助战")
                return dict(page=page,point=point,png=base64.b64encode(encode_png(self.im)).decode(),shot=self.last[1],box=vars(device.viewport))
            if op=="mark":
                from config_store import valid_xy
                if self.im is None or self.last!=(c["serial"],d["shot"]): raise ValueError("画面或设备已变化，请重新截取。")
                kind=d["kind"]
                xy=d["xy"]
                if not valid_xy(xy): raise ValueError("超出截图。")
                if kind in ("normal","fixed","extra"):
                    if not Vision(c).locate(self.im,"battle/冠位助战礼装编辑弹窗.png",threshold=.84):
                        raise ValueError("未识别出冠位三礼装弹窗，请先检查根目录与画面。")
                save_mark(c,kind,self.im,xy)
                if kind=="entry": c["entry"]=xy
                if kind in ("normal","fixed","extra"): c["grand"][kind]=xy
                save(c)
                return dict(c=c,msg="已记录。没有向游戏发送点击。")
            if op=="clearGrand":
                c["grand"]={}
                save(c)
                return dict(c=c,msg="已清除三槽坐标，请重新标记。")
            if op=="marks":
                v=Vision(c)
                names=list(v.marks)+list(c["grand"].keys())
                if v.mlb is not None: names.append("mlb")
                if v.mlb_team is not None: names.append("mlb_team")
                return dict(marks=list(set(names)))
            s=read_schedule(resolve_csv(c))
            if op in ("sample","preview","restore"):
                info=summary(s)
                self.preview=s.digest
                # 只读预览与正式进度完全分离。
                folder=DATA/"reports"
                file=folder/("排班核对_"+s.digest[:10]+".html")
                offline(s,file)
                self.report=file.read_bytes()
                self.log(f"读取 {s.path.name}，{len(s.segments)} 段，共 {info['total']} 局。")
                if op=="preview": save(c)
                return dict(c=c,count=info["total"],file=str(s.path),report=str(file),digest=s.digest,teams=info["teams"],
                            segments=[(k.key,k.team) for k in s.segments])
            if s.digest!=self.preview or d.get("digest")!=s.digest: raise HaltInput("请先点击“读取排班”。文件变动后需重新核对。")
            if c["start_segment"]>len(s.segments): raise ValueError("起始段号超出排班。")
            if op=="ready":
                from readiness import review
                rows=review(c,s,d.get("one") is True)
                save(c)
                return dict(rows=rows)
            if op=="localcheck":
                from local_check import inspect_install
                msg=inspect_install(c,s)
                return dict(msg=msg,warning="发现 0 项待核对" not in msg)
            if op=="teamcheck":
                blocked=False
                checked=set()
                notes=[]
                for seg in s.segments[c["start_segment"]-1:]:
                    info=describe(c,seg)
                    blocked |= bool(info.get("blocked"))
                    name=" / ".join(info["names"])
                    key=(name,info["mode"],seg.support_slot,tuple(info["warnings"]))
                    if key not in checked:
                        checked.add(key)
                        notes.append(name+" · 第 "+str(seg.support_slot)+" 位"+info["mode"]+"。"+" ".join(info["warnings"]))
                return dict(warning=blocked,msg=("需核对，未启动。" if blocked else "配队基础字段核对完成。")+f"共 {len(notes)} 种前排与助战组合。"+" ".join(notes[:3]))
            if op=="export":
                folder=export(c,s,Catalog(c,Vision(c)),c["chaldea"])
                return dict(msg=f"已导出 {len(s.segments)} 份编队草稿到 {folder}。请先在 MaaFgo 核对一份。")
            if op=="bench":
                group=s.segments[c["start_segment"]-1]
                slots="、".join(str(m.slot) for m in group.members)
                result=benchmark(c,group,ADB(c),Vision(c))
                return dict(msg=f"5 次中位耗时 · ADB 截图及标准化 {result['capture']} ms · 五槽识图 {result['recognition']} ms · 首次读库 {result['load']} ms。使用 {result['templates']} 张模板。位置 {slots} 分数 {result['scores']}。只测指定头像，不含翻页换人。")
            if op=="rehearse":
                rec=rehearse(c,s)
                parts=next((x for x in rec if len(x["requests"])>1),None)
                msg=f"演练完成 · {len(rec)} 段 · {sum(sum(x['success']) for x in rec)} 局 · 梦火候选 {sum(len(x['dream']) for x in rec)} 人次。"
                if parts: msg+=f"模拟第 {parts['no']} 段满仓。计划 {parts['requests'][0]} 局，刷 1 局后中断，只补 {parts['requests'][1]} 局。"
                self.log(msg)
                return dict(msg=msg)
            if op=="live":
                if d.get("ack")!=s.digest or d.get("command") not in ("start","resolved","audit") or type(d.get("one"))!=bool:
                    raise ValueError("请先确认实机联调。")
                validate_start(c,s,d["one"],d.get("allow_sale"),d.get("mlb_checked"))
                save(c)
                self.cancel.clear()
                self.busy=True
                threading.Thread(target=self.work,args=(c,s,d["command"],d.get("value"),d["one"]),daemon=False).start()
                return dict(msg="联调任务已提交，请看运行记录。")
            raise ValueError("未识别的操作。")

class HaltInput(ValueError): pass

class Local(BaseHTTPRequestHandler):
    def send(self,status,body,ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type",ctype+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def path_ok(self):
        return self.headers.get("Host")==self.server.host

    def do_GET(self):
        if not self.path_ok(): return self.send(403,b"{}")
        app=self.server.app
        if self.path=="/"+app.token+"/": return self.send(200,asset("gui/panel.html"),"text/html")
        if self.path.split("?")[0]=="/"+app.token+"/report" and app.report: return self.send(200,app.report,"text/html")
        self.send(404,b"{}")

    def do_POST(self):
        app=self.server.app
        if (not self.path_ok() or self.path!="/"+app.token+"/api" or
            self.headers.get("Origin")!="http://"+self.server.host or self.headers.get("X-Local-Panel")!="1"):
            return self.send(403,b"{}")
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<2000000: raise ValueError("请求长度错误。")
            body=app.handle(json.loads(self.rfile.read(n)))
            status=200
        except Exception as e:
            status=400
            body={"error":str(e)}
        self.send(status,json.dumps(body,ensure_ascii=False).encode())

    def log_message(self,*args): pass

def start_server():
    DATA.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(("127.0.0.1",0),Local)
    server.app=App()
    server.host="127.0.0.1:"+str(server.server_port)
    server.app.server=server
    return server,"http://"+server.host+"/"+server.app.token+"/"

def _raise_existing(force_browser):
    if not force_browser and desktop.raise_previous(): return
    previous=DATA/"current.url.txt"
    if previous.is_file() and (force_browser or not desktop.WINDOW_INFO.exists()):
        import re
        current=previous.read_text().strip()
        if re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/[a-f0-9]{48}/",current):
            if webbrowser.open(current): return
    desktop.dialog("面板已经启动，请查看任务栏。","已启动","info")

def _serve(server,url,mode):
    # 在独立窗口和兼容网页版之间切换时，保留同一个调度实例。
    current=DATA/"current.url.txt"
    current.write_text(url,encoding="ascii")
    runner=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.2},daemon=True)
    runner.start()
    try:
        if mode=="desktop":
            app=server.app
            app.window=desktop.Window(app)
            try:
                app.window.run(url)
                if not app.busy: return
                reason="窗口意外关闭，后台调度仍在运行。"
            except Exception as exc:
                reason="独立窗口暂时不可用。"+str(exc)
            finally:
                app.window=None
            app.log(reason)
            if app.busy:
                app.closing=False
                desktop.dialog(reason+"将通过兼容网页版显示任务进度。","查看进度")
            elif not desktop.dialog(reason+"\n\n是否使用兼容网页版？也可稍后双击 05_兼容网页版.bat。","打开方式","confirm"):
                return
            mode="browser"
        print("BBC-Watch  "+VERSION+"\n本机面板地址\n"+url,flush=True)
        if mode=="browser" and not webbrowser.open(url):
            if desktop.WINDOWS:desktop.dialog("请在本机浏览器中打开以下地址。\n"+url,"面板地址")
        while runner.is_alive():runner.join(.5)
    except KeyboardInterrupt:
        server.app.cancel.set()
    finally:
        if runner.is_alive():server.shutdown()
        server.server_close()
        try:current.unlink(missing_ok=True)
        except OSError:pass

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    mode="server" if "--no-browser" in sys.argv else (
        "browser" if "--browser" in sys.argv or not desktop.WINDOWS else "desktop")
    with (DATA/"instance.lock").open("a+b") as lock:
        if desktop.WINDOWS:
            import msvcrt
            lock.seek(0)
            try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                _raise_existing(mode=="browser")
                return
        server,url=start_server()
        _serve(server,url,mode)

if __name__=="__main__": main()
