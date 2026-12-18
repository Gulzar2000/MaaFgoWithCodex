"""Windows x64 窗口与系统提示。独立于游戏控制逻辑。"""
from __future__ import annotations
import ctypes as ct
from ctypes import wintypes as wt
import hashlib,os,sys,threading
from pathlib import Path
from config_store import DATA,VERSION,asset,atomic,write_json,read_json

WINDOW_INFO=DATA/"desktop.json"
HASH="2945a0464704341024548ce5fbbc9c02642a8b4d92c05e833c5f8c761172d526"
WINDOWS=sys.platform=="win32"
P=ct.c_void_p
I=ct.c_int
S=ct.c_ssize_t
U=ct.c_size_t
H=wt.HWND
UINT=wt.UINT
WM_CLOSE=0x10
WM_NCDESTROY=0x82
_TITLES="BBC-Watch Lite · 羁绊轮换调度台"

def _fn(lib,name,result,*args):
    f=getattr(lib,name)
    f.argtypes=args
    f.restype=result
    return f

def dialog(text,title="温馨提示",level="warning",owner=None):
    """显示原生模态框。确认操作默认选择否。兼容入口仍可使用系统弹窗。"""
    if not WINDOWS: return None
    show=_fn(ct.WinDLL("user32",use_last_error=True),"MessageBoxW",I,H,wt.LPCWSTR,wt.LPCWSTR,UINT)
    flags={"warning":0x30,"error":0x10,"info":0x40,"confirm":0x30|4|0x100}[level]
    code=show(owner,str(text).replace("\x00","")[:1650],"BBC-Watch Lite · "+title,flags|0x10000|0x40000)
    if not code: raise ct.WinError(ct.get_last_error())
    return code==6 if level=="confirm" else True

def result_notice(state,one,error="",cancelled=False):
    """仅在调度线程停止后提醒一次。连续执行中的段间交接无需人工确认。"""
    phase=state.get("phase","")
    lead=(f"第 {state['index']+1} 段 · 第 {state.get('key','?')} 局\n"
          f"本段累计完成 {state.get('completed',0)} 局。\n") if "index" in state else ""
    label={"full":"仓库已满","dream":"需要处理梦火","audit":"请核对已刷局数","interrupted":"调度中断",
           "return":"请核对关卡页面","editing":"请核对编队","running":"请确认 BBC 状态",
           "launching":"请确认 BBC 状态"}.get(phase)
    if error or label or cancelled:
        detail=error or state.get("note") or "请查看运行记录。"
        if phase in ("audit","running","launching") or cancelled:
            detail+="\n请先确认 BBC 已停止，并核对已完成的局数。"
        return ("warning",label or ("调度已停止" if cancelled else "联调已暂停"),lead+detail)
    if phase=="done": return ("info","排班完成",lead+"本次排班已经全部完成。")
    if one and phase=="map" and state.get("index",0)>0 and not state.get("completed",0):
        return ("info","单段完成",f"第 {state['index']} 段已完成，进度已保存。\n下一段尚未启动。")
    return None

def _library_path():
    raw=asset("native/webview.dll")
    if hashlib.sha256(raw).hexdigest()!=HASH: raise RuntimeError("窗口组件校验失败，请重新解压完整安装包。")
    dest=DATA/"runtime"/("webview-"+HASH[:16]+".dll")
    if not dest.is_file() or hashlib.sha256(dest.read_bytes()).hexdigest()!=HASH:
        atomic(dest,raw)
    return dest.resolve()

def raise_previous():
    """重复启动时只恢复本工具保存过且进程仍匹配的窗口。"""
    if not WINDOWS or not WINDOW_INFO.is_file(): return False
    try:
        r=read_json(WINDOW_INFO)
        hwnd=int(r['window'])
        pid=wt.DWORD()
        user=ct.WinDLL("user32")
        getpid=_fn(user,"GetWindowThreadProcessId",wt.DWORD,H,ct.POINTER(wt.DWORD))
        if not getpid(hwnd,ct.byref(pid)) or pid.value!=r["pid"]:return False
        if _fn(user,"IsIconic",I,H)(hwnd):
            _fn(user,"ShowWindow",I,H,I)(hwnd,9)
        _fn(user,"SetForegroundWindow",I,H)(hwnd)
        return True
    except (OSError,ValueError,TypeError,KeyError):
        return False

class Window:
    """WebView2 只显示本机地址。没有向网页暴露通用 Python 或系统命令接口。"""
    def __init__(self,app):
        self.app=app
        self.hwnd=None
        self.view=None
        self.fn=None
        self.ready=False
        self.shown=False

    def request_close(self):
        if not self.hwnd or not self.post(self.hwnd,WM_CLOSE,0,0):
            raise RuntimeError("窗口未就绪，请稍后再试。")

    def _subclass(self):
        # 防止按右上角关闭键后，真实战斗仍在后台继续执行。
        callback=ct.WINFUNCTYPE(S,H,UINT,U,S,U,U)
        com=ct.WinDLL("comctl32",use_last_error=True)
        install=_fn(com,"SetWindowSubclass",I,H,callback,U,U)
        remove=_fn(com,"RemoveWindowSubclass",I,H,callback,U)
        original=_fn(com,"DefSubclassProc",S,H,UINT,U,S)
        @callback
        def process(hwnd,message,wparam,lparam,tag,ref):
            try:
                if message==WM_CLOSE:
                    if self.app.busy:
                        dialog("调度还在运行。可以最小化窗口。\n若要退出，请先点“停止调度”，并确认 BBC 已停止。","仍在运行",owner=hwnd)
                        return 0
                    if not self.app.guard.acquire(False):
                        dialog("当前请求还未完成，请稍后再退出。","正在处理",owner=hwnd)
                        return 0
                    try:
                        if self.app.busy: return 0
                        self.app.closing=True
                    finally: self.app.guard.release()
                if message==WM_NCDESTROY:
                    remove(hwnd,self.fn,tag)
                    self.hwnd=None
                return original(hwnd,message,wparam,lparam)
            except Exception:
                if message==WM_CLOSE: return 0
                return original(hwnd,message,wparam,lparam)
        self.fn=process
        if not install(self.hwnd,self.fn,1,0):
            raise RuntimeError("无法安装窗口关闭保护。")

    def _layout(self):
        user=self.user
        rect=wt.RECT()
        info=_fn(user,"SystemParametersInfoW",I,UINT,UINT,P,UINT)
        if not info(48,0,ct.byref(rect),0): rect=wt.RECT(0,0,1200,800)
        dpi=_fn(user,"GetDpiForWindow",UINT,H)(self.hwnd) if hasattr(user,"GetDpiForWindow") else 96
        scale=max(1,dpi/96)
        w,h=rect.right-rect.left,rect.bottom-rect.top
        width=min(round(1280*scale),max(w-30,480))
        height=min(round(895*scale),max(h-28,360))
        target=_fn(user,"SetWindowPos",I,H,H,I,I,I,I,UINT)
        target(self.hwnd,None,rect.left+(w-width)//2,rect.top+(h-height)//2,width,height,0x0044)
        _fn(user,"ShowWindow",I,H,I)(self.hwnd,5)
        _fn(user,"SetForegroundWindow",I,H)(self.hwnd)

    def run(self,url):
        if not WINDOWS or ct.sizeof(P)!=8:raise OSError("独立窗口仅支持 Windows 64 位。")
        self.user=ct.WinDLL("user32",use_last_error=True)
        self.post=_fn(self.user,"PostMessageW",I,H,UINT,U,S)
        if hasattr(self.user,"SetProcessDpiAwarenessContext"):
            _fn(self.user,"SetProcessDpiAwarenessContext",I,P)(P(-4))
        # 给本程序单独的渲染缓存，避免使用用户浏览器的个人配置。
        cache=DATA/"window-cache"
        cache.mkdir(parents=True,exist_ok=True)
        lib=ct.CDLL(str(_library_path()))
        create=_fn(lib,"webview_create",P,I,P)
        destroy=_fn(lib,"webview_destroy",I,P)
        hwnd=_fn(lib,"webview_get_window",H,P)
        title=_fn(lib,"webview_set_title",I,P,ct.c_char_p)
        size=_fn(lib,"webview_set_size",I,P,I,I,I)
        navigate=_fn(lib,"webview_navigate",I,P,ct.c_char_p)
        loop=_fn(lib,"webview_run",I,P)
        old=os.environ.get("WEBVIEW2_USER_DATA_FOLDER")
        os.environ["WEBVIEW2_USER_DATA_FOLDER"]=str(cache.resolve())
        try: self.view=create(0,None)
        finally:
            if old is None: os.environ.pop("WEBVIEW2_USER_DATA_FOLDER",None)
            else: os.environ["WEBVIEW2_USER_DATA_FOLDER"]=old
        if not self.view: raise RuntimeError("未能启动 WebView2，请检查系统的 Microsoft Edge WebView2 运行时。")
        try:
            self.hwnd=hwnd(self.view)
            if not self.hwnd: raise RuntimeError("没有取得独立窗口。")
            self._subclass()
            title(self.view,(_TITLES+"  v"+VERSION).encode("utf-8"))
            size(self.view,720,510,1)
            self._layout()
            write_json(WINDOW_INFO,{"window":self.hwnd,"pid":os.getpid()})
            self.ready=True
            if navigate(self.view,url.encode("ascii"))<0:raise RuntimeError("无法载入本机面板。")
            self.shown=True
            code=loop(self.view)
            if code<0: raise RuntimeError("窗口消息循环中断。")
        finally:
            self.ready=False
            try:WINDOW_INFO.unlink(missing_ok=True)
            except OSError:pass
            destroy(self.view)
            self.view=None
            self.hwnd=None
