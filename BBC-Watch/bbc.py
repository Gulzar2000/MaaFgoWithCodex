"""Command interface for the installed BBchannel desktop application."""
import argparse, ctypes as c, json, time, sys, subprocess
from ctypes import wintypes as w
import observer as o
from watch import bounded_check
u,k=o.u,o.k
u.GetClipboardData.restype=w.HANDLE
k.GlobalLock.restype=c.c_void_p
k.CreateMutexW.restype=w.HANDLE

def lock():
    k.SetLastError(0)
    h=k.CreateMutexW(None,False,r'Local\BBCWatchControl')
    if not h or k.GetLastError()==183: raise RuntimeError('已有控制任务')
    return h

def state():
    s,body,h,_,_=bounded_check()
    return s,body,h

def report(s,body,h):
    print(json.dumps(dict(state=s,message=body,hwnd=h),ensure_ascii=False),flush=True)

def guard(h,expected):
    s,body,current=state()
    if current!=h or s!=expected: raise RuntimeError(f'预期 {expected}，实际 {s} {body}')
    if u.GetForegroundWindow()!=h: raise RuntimeError('BBC 不在前台，已中止')

def focus(h,s):
    if not h: raise RuntimeError('未找到唯一 BBC 窗口')
    if u.GetForegroundWindow()!=h:
        u.keybd_event(18,0,0,0);u.keybd_event(18,0,2,0)
        u.SetForegroundWindow(h)
        time.sleep(.35)
    guard(h,s)

def click(h,x,y,expected='idle'):
    guard(h,expected)
    rect=w.RECT()
    u.GetClientRect(h,c.byref(rect))
    pt=w.POINT(round(x*rect.right/800),round(y*rect.bottom/580))
    u.ClientToScreen(h,c.byref(pt))
    if u.GetAncestor(u.WindowFromPoint(pt),2)!=h: raise RuntimeError('窗口被遮挡')
    if not u.SetCursorPos(pt.x,pt.y): raise RuntimeError('鼠标定位失败')
    time.sleep(.08)
    actual=w.POINT()
    u.GetCursorPos(c.byref(actual))
    if (actual.x,actual.y)!=(pt.x,pt.y) or u.GetForegroundWindow()!=h: raise RuntimeError('焦点改变')
    u.mouse_event(2,0,0,0,0);u.mouse_event(4,0,0,0,0)
    time.sleep(.26)

def key(h,value,ctrl=False):
    if u.GetForegroundWindow()!=h: raise RuntimeError('焦点改变')
    if ctrl: u.keybd_event(17,0,0,0)
    try:
        u.keybd_event(value,0,0,0);u.keybd_event(value,0,2,0)
    finally:
        if ctrl: u.keybd_event(17,0,2,0)
    time.sleep(.09)

def field(h):
    def white():
        img=o.ImageGrab.grab(window=h).convert('RGB').resize((800,580))
        return sum(min(img.getpixel((x,y)))>230 for x in range(210,288,3) for y in range(299,323,3))>110
    if not white(): click(h,157,310)
    if not white(): raise RuntimeError('未识别到次数输入框')
    click(h,251,310)

def read(h):
    key(h,65,True)
    before=u.GetClipboardSequenceNumber()
    key(h,67,True)
    if before==u.GetClipboardSequenceNumber() or not u.OpenClipboard(None):
        raise RuntimeError('无法复核次数')
    try:
        data=w.HANDLE(u.GetClipboardData(13))
        ptr=k.GlobalLock(data)
        if not ptr: raise RuntimeError('没有次数文本')
        try: value=c.wstring_at(ptr)
        finally: k.GlobalUnlock(data)
    finally: u.CloseClipboard()
    if not value.removeprefix('-').isascii() or not value.removeprefix('-').isdigit() or len(value)>12:
        raise RuntimeError('次数无效')
    return value

def put(h,value):
    guard(h,'idle')
    key(h,65,True)
    for ch in value: key(h,189 if ch=='-' else ord(ch))
    if read(h)!=value: raise RuntimeError('次数回读不一致，禁止启动')
    key(h,39)

def wait(h,timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        s,b,current=state()
        if h!=current or s!='running':
            report(s,b,current)
            return 0 if h==current and s=='complete' else 2
        time.sleep(2)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')

def wait_with_monitor(h,timeout,still_limit=180,progress_limit=600,detect_full=False):
    from watch import Batch, capture
    batch=Batch()
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        s,body,current,_,counter=bounded_check()
        now=time.monotonic()
        event=batch.observe(s,current,counter,now,progress_limit)
        if current and current!=h and not event:
            event='replaced'
        im=capture() if s=='running' or (detect_full and s=='halt') else None
        if detect_full and current==h:
            import burn
            if burn.overflow(im): return 2,'inventory',body
        if not event and s=='running':
            event=batch.game(im,time.monotonic(),still_limit)
        if event:
            report(s,body,current)
            if event=='complete' and current==h:
                return 0,'complete',body
            return 2,event,body
        time.sleep(5)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')

def dismiss_stop_dialog(timeout=8):
    s,_,h=state()
    if s=='idle': return True
    if s not in ('complete','halt','disconnected','dialog') or not h:
        return False
    for d in o.windows():
        if o.pid(d)!=o.pid(h): continue
        name=o.title(d)
        cls=c.create_unicode_buffer(128)
        o.u.GetClassNameW(d,cls,128)
        if name.startswith('脚本停止') or (s=='dialog' and cls.value=='#32770'):
            u.PostMessageW(d,16,0,0)
            until=time.monotonic()+timeout
            while time.monotonic()<until:
                time.sleep(.3)
                status,_,current=state()
                if current==h and status=='idle': return True
                if current not in (None,h): break
            break
    return False

def read_remaining_count(fallback=None):
    try:
        s,_,h=state()
        if s!='idle' or not h: return fallback
        focus(h,'idle')
        field(h)
        val=int(read(h))
        return val if 1<=val<=999 else fallback
    except Exception:
        return fallback

def execute(action,count=None,timeout=43200):
    s,b,h=state()
    if action=='status':
        report(s,b,h)
        return int(s in ('missing','ambiguous','hung','unknown'))
    if action=='open':
        if s=='missing':
            subprocess.Popen([str(o.EXE)],cwd=o.ROOT)
            for _ in range(30):
                time.sleep(1)
                s,b,h=state()
                if s=='idle': break
        report(s,b,h)
        return 0 if s=='idle' else 2
    if action=='wait':
        if not h: raise RuntimeError(s)
        return wait(h,timeout)
    if action=='dismiss':
        if s!='complete': raise RuntimeError('仅关闭已正常完成的弹窗')
        for d in o.windows():
            if o.pid(d)==o.pid(h) and o.title(d).startswith('脚本停止') and o.classify(o.dialog_text(d))=='complete':
                u.PostMessageW(d,16,0,0)
                until=time.monotonic()+8
                while time.monotonic()<until:
                    time.sleep(.3)
                    status,_,current=state()
                    if current==h and status=='idle': return 0
                    if current not in (None,h) or status not in ('complete','running','unknown'): break
                break
        raise RuntimeError('未确认返回空闲')
    if action=='stop':
        focus(h,'running')
        click(h,387,515,'running')
        time.sleep(1)
        result=state()
        report(*result)
        return 0 if result[0] in ('idle','halt','complete') else 2
    if action not in ('count','selftest') and (not count or not 1<=count<=999): raise ValueError('次数要求 1..999')
    focus(h,'idle')
    field(h)
    old=read(h)
    if action=='count': print(old);return 0
    if action=='selftest':
        try: put(h,'2' if old!='2' else '3')
        finally: put(h,old)
        print('次数写入及恢复通过',old)
        return 0
    put(h,str(count))
    print('count',count,flush=True)
    if action=='set': return 0
    if not o.foreground(): raise RuntimeError('指定模拟器未显示 FGO')
    if json_read_shutdown(h): raise RuntimeError('BBC 配置启用了关机')
    if read(h)!=str(count): raise RuntimeError('次数改变')
    click(h,387,515)
    end=time.monotonic()+5
    while True:
        time.sleep(.3)
        result=state()
        if result[0]!='idle' or result[2]!=h or time.monotonic()>=end: break
    report(*result)
    if result[0]!='running' or result[2]!=h: return 2
    return wait(h,timeout) if action=='run' else 0

def json_read_shutdown(h):
    exe=o.executable(o.pid(h))
    if exe not in (o.ORIGINAL,o.EXE):
        raise RuntimeError('BBC 实例发生变化')
    path=exe.parents[2]/'UIsettings.json'
    return int(json.loads(path.read_text(encoding='utf-8-sig'))['shutdown'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices='open status count set start run wait dismiss stop selftest'.split())
    p.add_argument('count',type=int,nargs='?')
    p.add_argument('--timeout',type=int,default=43200)
    a=p.parse_args()
    if a.timeout<=0: p.error('timeout')
    if a.action not in ('status','wait','stop'): mutex=lock()
    return execute(a.action,a.count,a.timeout)

if __name__=='__main__':
    try: sys.exit(main())
    except Exception as e: print(str(e),file=sys.stderr);sys.exit(2)
