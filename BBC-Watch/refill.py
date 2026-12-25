"""CN refill dialog. One explicitly selected apple per re-entry, never substitute."""
from pathlib import Path
from functools import lru_cache
from dataclasses import dataclass
import time
from PIL import Image, ImageChops, ImageStat
import observer as o
import _shared

_shared.ensure()
from bbc_shared.viewport import BlankFrame, infer_viewport_pil, normalize_pil

ROOT=Path(__file__).parent/'refill_ui'
POSITIONS=dict(header=(534,34),blue=(319,297),copper=(319,444),fruit=(318,116),quantity=(489,353),
               digit=(740,355),question=(392,501),decide=(719,557))

@lru_cache(None)
def template(key):
    with Image.open(ROOT/(key+'.png')) as img:
        return img.convert('RGB')

def seen(im,*keys):
    try:
        im=normalize_pil(im,(1280,720))[0]
    except (BlankFrame,ValueError):
        return False
    for key in keys:
        if key=='copper_any_confirm':
            import cv2,numpy as np
            ref=template('copper').crop((0,0,412,56))
            score=cv2.matchTemplate(np.asarray(im.crop((312,109,742,233))),
                np.asarray(ref),cv2.TM_CCOEFF_NORMED).max()
            if score<.94: return False
            continue
        if key=='copper_confirm':
            import cv2,numpy as np
            # Match the entire copper row (icon, name and +10) at the modal position.
            score=cv2.matchTemplate(np.asarray(im.crop((312,109,742,233))),
                np.asarray(template('copper')),cv2.TM_CCOEFF_NORMED).max()
            if score<.94: return False
            continue
        if key=='copper_any':
            ref=template('copper').crop((0,0,412,56))
            x,y=POSITIONS['copper']
        elif key=='count_suffix_any':
            for q0,q1 in ((60,248),(276,305)):
                ref=template('quantity').crop((q0,0,q1,34))
                x,y=489+q0,353
                delta=ImageChops.difference(im.crop((x,y,x+ref.width,y+ref.height)),ref)
                if max(ImageStat.Stat(delta).mean)>5: return False
            continue
        elif key=='count_suffix':
            ref=template('quantity').crop((60,0,305,34))
            x,y=549,353
        else:
            ref=template(key)
            x,y=POSITIONS[key]
        delta=ImageChops.difference(im.crop((x,y,x+ref.width,y+ref.height)),ref)
        if max(ImageStat.Stat(delta).mean)>5: return False
        if key=='digit' and sum(delta.convert('L').histogram()[55:])>6: return False
    return True

def guard():
    import bbc
    if bbc.get_mode()=='tcp':
        state,_,_,status,_,_=bbc._tcp_snapshot()
        bbc._check_tcp_device(status)
        if state!='idle' or not o.foreground():
            raise RuntimeError('BBC TCP 或游戏前台发生变化')
        return
    s,_,h=o.observe()
    if s!='alive' or o.button(h)[0]!='idle' or not o.foreground():
        raise RuntimeError('BBC 或游戏前台发生变化')

def checked(*keys):
    guard()
    frame=o.frame()
    if not seen(frame,*keys): raise RuntimeError('补体核对失败 '+','.join(keys))
    return frame

def act(frame,x,y):
    guard()
    px,py=infer_viewport_pil(frame).map_point(x,y,1280,720)
    o.adb(f'shell:input tap {px} {py}')
    time.sleep(1.1)

@dataclass
class Budget:
    remaining:int=0
    pending:bool=False
    used:int=0
    kind:str='blue'

    def refill(self,record):
        if self.pending or self.remaining<=0 or self.kind not in ('blue','copper','any_apple'):
            raise RuntimeError('重进果实预算不足、类型错误或前次补体尚未核实')
        im=checked('header')
        if self.kind=='any_apple':
            if not (seen(im,'blue') or seen(im,'copper_any')):
                guard()
                vp=infer_viewport_pil(im)
                sx,sy1=vp.map_point(640,round(720*.71),1280,720)
                _,sy2=vp.map_point(640,round(720*.21),1280,720)
                o.adb(f'shell:input swipe {sx} {sy1} {sx} {sy2} 520')
                time.sleep(1.2)
                im=checked('header')
            if seen(im,'copper_any'):
                choice='copper_any'
            elif seen(im,'blue'):
                choice='blue'
            else:
                raise RuntimeError('未找到可用果实（青铜/赤铜），拒绝使用圣晶石')
            act(checked('header',choice),374,497 if choice=='copper_any' else 350)
            keys=(('copper_any_confirm','decide') if choice=='copper_any'
                  else ('fruit','quantity','digit','question','decide'))
            checked(*keys)
            self.pending=True
            self.remaining-=1
            record('any_apple_pending',self.remaining)
            act(checked(*keys),838,582)
            return
        if not seen(im,self.kind):
            guard()
            vp=infer_viewport_pil(im)
            sx,sy1=vp.map_point(640,round(720*.71),1280,720)
            _,sy2=vp.map_point(640,round(720*.21),1280,720)
            o.adb(f'shell:input swipe {sx} {sy1} {sx} {sy2} 520')
            time.sleep(1.2)
        checked('header',self.kind)
        act(checked('header',self.kind),374,350 if self.kind=='blue' else 497)
        keys=(('fruit','quantity','digit','question','decide') if self.kind=='blue'
              else ('copper_confirm','count_suffix','digit','decide'))
        checked(*keys)
        self.pending=True
        self.remaining-=1
        record(self.kind+'_pending',self.remaining)
        act(checked(*keys),838,582)

    def finish(self,record):
        if self.pending:
            self.pending=False
            self.used+=1
            record(self.kind+'_complete',self.remaining)
