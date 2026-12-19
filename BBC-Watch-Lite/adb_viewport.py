"""只操作明确指定的 ADB 设备。对边框不确定时拒绝点击。"""
from __future__ import annotations
from pathlib import Path
import subprocess
import re
import _shared

_shared.ensure()
from bbc_shared.adb_util import list_authorized_local_devices, validate_local_endpoint
from bbc_shared.paths import find_adb_exe
from bbc_shared.viewport import BlankFrame, Viewport, infer_viewport

def vision():
    try:
        import cv2
        import numpy as np
    except ImportError as e:
        raise RuntimeError("当前 Python 缺少 OpenCV 或 NumPy，请用 MaaFgo 内的 python 启动。") from e
    return cv2,np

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

endpoint = validate_local_endpoint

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
    exe=find_adb_exe([Path(c['adb'])] if c.get('adb') else (), root=root, bbc_dir=bbc)
    if not exe:raise ValueError('请先选择 BBC 目录，或在上方选择 adb.exe。')
    return dict(exe=str(exe),devices=list_authorized_local_devices(exe))
