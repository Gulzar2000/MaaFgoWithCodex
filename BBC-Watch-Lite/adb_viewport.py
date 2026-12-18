"""只操作明确指定的 ADB 设备。对边框不确定时拒绝点击。"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from config_store import valid_xy

def vision():
    try:
        import cv2
        import numpy as np
    except ImportError as e:
        raise RuntimeError("当前 Python 缺少 OpenCV 或 NumPy，请用 MaaFgo 内的 python 启动。") from e
    return cv2,np

@dataclass(frozen=True)
class Viewport:
    x:int
    y:int
    w:int
    h:int

    def pixel(self,xy):
        if not valid_xy(xy): raise ValueError("坐标不在有效游戏画面内。")
        return self.x+round(xy[0]*(self.w-1)),self.y+round(xy[1]*(self.h-1))

    def ratio(self,x,y):
        p=((x-self.x)/(self.w-1),(y-self.y)/(self.h-1))
        if not valid_xy(p): raise ValueError("点击落在边框。")
        return p

    def crop(self,im):
        cv,_=vision()
        box=im[self.y:self.y+self.h,self.x:self.x+self.w]
        if box.shape[:2]==(720,1280):return box
        return cv.resize(box,(1280,720),interpolation=cv.INTER_AREA if self.w>=1280 else cv.INTER_LINEAR)

class BlankFrame(ValueError):
    """切页过渡帧。不得用它定位或重放上一次点击。"""

def infer_viewport(im):
    """取长边两端连续黑色或蓝色边带，兼容不对称及四周加框。"""
    cv,np=vision()
    h,w=im.shape[:2]
    if w<h or h<180: raise ValueError(f"需要完整的横屏截图，当前为 {w}×{h}。")
    small=cv.resize(im,(min(480,w),min(270,h)),interpolation=cv.INTER_AREA)
    if cv.meanStdDev(small)[1].max()<6: raise BlankFrame("截到纯色或黑屏，请等待游戏显示。")
    def bands_for(a):
        b,g,r=cv.split(a)
        blue=(b.astype('int16')>r.astype('int16')+15)&(b.astype('int16')>=g.astype('int16')+4)
        dark=(b<26)&(g<26)&(r<26)
        uniform=a.astype('float32').std(axis=1).max(axis=1)<22
        bands=(dark.mean(axis=1)>.985)|((blue.mean(axis=1)>.965)&uniform)
        return bands
    def edge(a):
        # 只检查边缘连续色带。遇到首个非边框像素行就停止，保留原判据。
        start,step=0,4
        while start<len(a):
            bands=bands_for(a[start:start+step])
            if not bands.all(): return start+int(bands.argmin())
            start+=len(bands)
            step=min(128,step*4)
        return start
    def border(a):
        return edge(a),edge(a[::-1])
    # 先检测长边以减少四角边框的干扰。
    if w/h>=16/9:
        left,right=border(im[h//5:h*4//5].transpose(1,0,2))
        top,bottom=border(im[:,w//5:w*4//5])
    else:
        top,bottom=border(im[:,w//5:w*4//5])
        left,right=border(im[h//5:h*4//5].transpose(1,0,2))
    width,height=w-left-right,h-top-bottom
    def aspect_ok(a,b): return b>0 and abs(a-16*b/9)<=max(3,0.004*a)
    # 游戏标题本身也可能偏蓝。宽松裁边失败时再找连续纯色边，
    # 仅在实际剩余区域严格为 16:9 时采用，绝不猜测中心偏移。
    if width*9==height*16 and min(width,height)>160 and width>w*.55 and height>h*.55:
        return Viewport(left,top,width,height)
    if w*9!=h*16:
        def solid(a):
            color=a[0,len(a[0])//2]
            b,g,r=map(int,color)
            if not (max(b,g,r)<26 or (b>r+15 and b>=g+4)): return 0
            for start in range(0,len(a),32):
                same=(a[start:start+32]==color).all(axis=(1,2))
                if not same.all():return start+int(same.argmin())
            return len(a)
        cols=im[h//5:h*4//5].transpose(1,0,2)
        rows=im[:,w//5:w*4//5]
        l,r=solid(cols),solid(cols[::-1])
        t,b=solid(rows),solid(rows[::-1])
        cw,ch=w-l-r,h-t-b
        if cw*9==ch*16 and cw>w*.55 and ch>max(160,h*.55):
            return Viewport(l,t,cw,ch)
    if aspect_ok(w,h):
        return Viewport(0,0,w,h)
    if aspect_ok(width,height) and min(width,height)>160 and width>w*.55 and height>h*.55:
        return Viewport(left,top,width,height)
    # 蓝色背景可能带装饰，中心裁切也必须有左右或上下边带证据。
    if w/h>16/9:
        delta=w-round(h*16/9)
        if abs(left+right-delta)<=4: return Viewport(left,0,w-left-right,h)
    else:
        delta=h-round(w*9/16)
        if abs(top+bottom-delta)<=4: return Viewport(0,top,w,h-top-bottom)
    raise ValueError(f"未能确认 {w}×{h} 的黑边或蓝边，已停止。可先将 MuMu 改为 16∶9。")

def load_png(data):
    cv,np=vision()
    im=cv.imdecode(np.frombuffer(data,dtype=np.uint8),cv.IMREAD_COLOR)
    if im is None: raise ValueError("无法读取图像。请确认截图是完整的 PNG。")
    return im

def encode_png(im):
    cv,_=vision()
    ok,b=cv.imencode(".png",im)
    if not ok: raise ValueError("截图编码失败。")
    return b.tobytes()

def endpoint(serial):
    # BBC 的 connect_adb 接收 ip:port，因此只允许一个明确的本地终端。
    if not re.fullmatch(r"(127\.0\.0\.1|localhost):[0-9]{1,5}",serial) or not 1<=int(serial.rsplit(":",1)[1])<=65535:
        raise ValueError("请填写 MuMu 本机 ADB 地址，例如 127.0.0.1 加英文冒号和实例端口。")
    return serial

class ADB:
    def __init__(self,c,guard=lambda:None):
        self.serial=c["serial"].strip()
        if not self.serial or not re.fullmatch(r"[a-zA-Z0-9_.:-]+",self.serial) or self.serial.startswith("-"):
            raise ValueError("请指定 MuMu 的 ADB 设备地址。")
        self.exe=Path(c["adb"])
        if not self.exe.is_file() or self.exe.name.lower() not in ("adb","adb.exe","adb_server.exe","mumuadb.exe"):
            raise ValueError("请选择 MuMu 或 BBC 自带的 adb.exe。")
        self.guard=guard
        self.viewport=None
        self.original=None
        if c["connect"]: self._cmd("connect",endpoint(self.serial),device=False)
        if self._cmd("get-state").strip()!=b"device": raise RuntimeError("设备未连接或未授权。")

    def _cmd(self,*parts,device=True):
        args=[str(self.exe)]+(["-s",self.serial] if device else [])+list(parts)
        try:
            p=subprocess.run(args,capture_output=True,timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except subprocess.TimeoutExpired as e:
            raise RuntimeError("ADB 超时，请确认 MuMu 正在运行并允许本地 ADB。") from e
        if p.returncode: raise RuntimeError("ADB 未成功。"+p.stderr.decode("utf-8","replace")[:280])
        return p.stdout

    def shot(self):
        im=load_png(self._cmd("exec-out","screencap","-p"))
        box=infer_viewport(im)
        shape=im.shape[:2]
        if self.viewport and (shape!=self.original or max(abs(a-b) for a,b in zip(vars(box).values(),vars(self.viewport).values()))>3):
            raise RuntimeError("游戏有效视口在本次执行中变化，请先暂停并重新取样。")
        if self.viewport is None: self.viewport,self.original=box,shape
        return self.viewport.crop(im)

    def action(self,*args):
        if not self.viewport: raise RuntimeError("请先截图。")
        self.guard()
        self._cmd("shell","input",*map(str,args))

    def tap(self,x,y):
        self.action("tap",*self.viewport.pixel((x/1279,y/719)))

    def swipe(self,start,end,ms):
        a,b=[self.viewport.pixel((x/1279,y/719)) for x,y in (start,end)]
        self.action("swipe",*a,*b,ms)

    def back(self): self.action("keyevent",4)

def connected_devices(c):
    """只列举当前 ADB 服务返回的本地已授权 TCP 设备，不扫描端口。"""
    root=Path(c['root'])
    bbc=Path(c['bbc_dir']) if c['bbc_dir'] else root/'BBchannel'
    paths=[Path(c['adb']),root/'adb.exe',root/'platform-tools/adb.exe',bbc/'adb.exe']
    paths.extend(bbc/'dist'/variant/'airtest/core/android/static/adb/windows/adb.exe'
                 for variant in ('BBchannel64','BBchannel'))
    exe=next((p for p in paths if p.name.lower() in ('adb.exe','adb','adb_server.exe','mumuadb.exe') and p.is_file()),None)
    if not exe:raise ValueError('请先选择 BBC 目录，或在上方选择 adb.exe。')
    result=subprocess.run([str(exe),'devices'],capture_output=True,timeout=10,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('无法列出设备，请确认 ADB 可用。')
    devices=[]
    for row in result.stdout.decode('utf8','replace').splitlines():
        items=row.split()
        if len(items)<2 or items[1]!='device':continue
        try:address=endpoint(items[0])
        except ValueError:continue
        if address not in devices:devices.append(address)
    return dict(exe=str(exe),devices=devices)
