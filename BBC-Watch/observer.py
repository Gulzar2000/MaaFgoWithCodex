"""Windows BBC 3.95 and local ADB observations. Never restart the ADB server."""
import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
import io, os, socket, re
from pathlib import Path
from PIL import Image, ImageGrab, ImageChops, ImageStat
import numpy as np
import _shared

_shared.ensure()
from bbc_shared.bbc_profile import is_bbc_complete_message

ROOT = Path(__file__).resolve().parent/'runtime/BBchannel'
ORIGINAL = Path(os.environ.get('BBC_HOME',r'E:\game\BBchannel'))/'dist/BBchannel64/BBchannel.exe'
EXE = ROOT / 'dist/BBchannel64/BBchannel.exe'
SERIAL = os.environ.get('BBC_ADB_SERIAL','127.0.0.1:16384')
u = c.windll.user32
k = c.windll.kernel32
u.SetProcessDPIAware()
k.OpenProcess.restype = w.HANDLE
CALL = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

def windows(parent=None):
    result = []
    callback = CALL(lambda h,_: result.append(h) is None)
    if parent:
        u.EnumChildWindows(parent, callback, 0)
    else:
        u.EnumWindows(callback, 0)
    return result

def pid(h):
    p = w.DWORD()
    u.GetWindowThreadProcessId(h,c.byref(p))
    return p.value

def executable(p):
    handle = w.HANDLE(k.OpenProcess(0x1000, False, p))
    if not handle: return None
    try:
        buf, size = c.create_unicode_buffer(4096), w.DWORD(4096)
        if k.QueryFullProcessImageNameW(handle,0,buf,c.byref(size)):
            return Path(buf.value)
    finally:
        k.CloseHandle(handle)

def title(h):
    buf = c.create_unicode_buffer(512)
    u.GetWindowTextW(h,buf,len(buf))
    return buf.value

def dialog_text(h):
    parts = []
    for child in windows(h):
        cls = c.create_unicode_buffer(128)
        u.GetClassNameW(child,cls,len(cls))
        if cls.value.lower() == 'static':
            buf = c.create_unicode_buffer(2048)
            if u.SendMessageTimeoutW(child,13,len(buf),buf,2,300,c.byref(c.c_size_t())):
                parts.append(buf.value.strip())
    return ' '.join(parts).strip()

def classify(body):
    if is_bbc_complete_message(body, allow_script=False):
        return 'complete'
    if '未连接游戏设备' in body: return 'disconnected'
    return 'halt'

def observe():
    visible = [h for h in windows() if u.IsWindowVisible(h)]
    mains = [h for h in visible if title(h).startswith('BBchannel') and executable(pid(h)) in (EXE, ORIGINAL)]
    if len(mains)!=1:
        return ('missing' if not mains else 'ambiguous','',None)
    h = mains[0]
    for other in visible:
        if other==h or pid(other)!=pid(h): continue
        name = title(other)
        if name.startswith('脚本停止'):
            body = dialog_text(other)
            return classify(body),body,h
        cls = c.create_unicode_buffer(128)
        u.GetClassNameW(other,cls,128)
        if cls.value=='#32770':
            return 'dialog',name+' '+dialog_text(other),h
    if u.IsHungAppWindow(h): return 'hung','',h
    return 'alive','',h

def bbc_asset_root():
    if (ROOT / 'assets').is_dir():
        return ROOT
    original_root = ORIGINAL.parents[2]
    if (original_root / 'assets').is_dir():
        return original_root
    sibling = Path(__file__).resolve().parent.parent / 'BBchannel'
    if (sibling / 'assets').is_dir():
        return sibling
    return ROOT

@lru_cache(maxsize=4)
def _button_template(root, key):
    with Image.open(root / f'assets/UIimage/{key}.png') as src:
        return src.convert('RGB').resize((100, 100)).crop((27, 36, 73, 64))

@lru_cache(maxsize=4)
def _reconnect_template(root, width):
    with Image.open(root / 'assets/battle/CH/reconnect.png') as src:
        scale = width / 1920
        return np.asarray(src.convert('L').resize(tuple(round(v * scale) for v in src.size)), dtype=np.float32)

def button(h):
    if not h or u.IsIconic(h): return 'unknown',{}
    im = ImageGrab.grab(window=h).convert('RGB')
    if abs(im.width/im.height-800/580)>.04: return 'unknown',{}
    # BBC fixed-size layout, coordinates relative to client area.
    im = im.resize((800,580))
    asset_root = bbc_asset_root()
    scores = {}
    for key in ('start','stop'):
        tpl = _button_template(asset_root, key)
        scores[key] = round(min(sum(ImageStat.Stat(ImageChops.difference(tpl,
            im.crop((x,y,x+46,y+28)))).mean)/3
            for x in range(360,369) for y in range(497,506)),2)
    best = min(scores,key=scores.get)
    state = 'running' if best=='stop' else 'idle'
    if scores[best]>27 or abs(scores['start']-scores['stop'])<6: state='unknown'
    return state,scores

def adb(command):
    with socket.create_connection(('127.0.0.1',5037),3) as s, s.makefile('rb') as f:
        s.settimeout(6)
        for req in ('host:transport:'+SERIAL,command):
            data=req.encode()
            s.sendall(f'{len(data):04x}'.encode()+data)
            if f.read(4)!=b'OKAY': raise OSError('ADB unavailable for '+SERIAL)
        data=f.read(16*1024*1024)
        if len(data)>=16*1024*1024: raise OSError('ADB overflow')
        return data

def foreground():
    raw=adb('shell:dumpsys activity activities | grep -E "ResumedActivity|topResumedActivity"')
    return b' com.bilibili.fatego/' in raw

def frame():
    if not foreground(): raise OSError('FGO not foreground')
    raw=adb('exec:screencap -p')
    with Image.open(io.BytesIO(raw)) as im:
        return im.convert('RGB')

def screen():
    raw=adb('exec:screencap -p')
    with Image.open(io.BytesIO(raw)) as im:
        return im.convert('RGB')

def retry_target(im):
    """Only accept one close match to the bundled Chinese 重试 label."""
    gray=np.asarray(im.convert('L'),dtype=np.float32)
    tpl=_reconnect_template(bbc_asset_root(), im.width)
    h,wid=tpl.shape
    if h<15 or wid<30: return None
    y0,y1=int(im.height*.40),int(im.height*.85)
    x0,x1=int(im.width*.40),int(im.width*.85)
    if y1+h>im.height or x1+wid>im.width: return None
    mask=np.ones((y1-y0,x1-x0),dtype=bool)
    for color in (0,255):
        pts=np.argwhere(abs(tpl-color)<15)
        for y,x in pts[::max(1,len(pts)//24)]:
            mask &= abs(gray[y0+y:y1+y,x0+x:x1+x]-color)<85
    hits=[]
    if mask.sum()>500: return None
    for y,x in np.argwhere(mask):
        y,x=int(y+y0),int(x+x0)
        err=np.abs(gray[y:y+h,x:x+wid]-tpl).mean()
        if err<16: hits.append((float(err),x+wid//2,y+h//2))
    if not hits: return None
    _,x,y=min(hits)
    if any(abs(x-a)+abs(y-b)>6 for _,a,b in hits): return None
    return x,y



