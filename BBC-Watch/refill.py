"""CN refill dialog. One explicitly selected apple per re-entry, never substitute."""
from pathlib import Path
from functools import lru_cache
from dataclasses import dataclass
import time
from PIL import Image, ImageChops, ImageStat
import observer as o

ROOT=Path(__file__).parent/'refill_ui'
POSITIONS=dict(header=(534,34),blue=(319,297),copper=(319,444),fruit=(318,116),quantity=(489,353),
               digit=(740,355),question=(392,501),decide=(719,557))

@lru_cache(None)
def template(key):
    with Image.open(ROOT/(key+'.png')) as img:
        return img.convert('RGB')

def seen(im,*keys):
    if abs(im.width/im.height-16/9)>.01: return False
    im=im.convert('RGB').resize((1280,720))
    for key in keys:
        if key=='copper_confirm':
            import cv2,numpy as np
            # Match the entire copper row (icon, name and +10) at the modal position.
            score=cv2.matchTemplate(np.asarray(im.crop((312,109,742,233))),
                np.asarray(template('copper')),cv2.TM_CCOEFF_NORMED).max()
            if score<.94: return False
            continue
        if key=='count_suffix':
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
    o.adb(f'shell:input tap {round(x*frame.width/1280)} {round(y*frame.height/720)}')
    time.sleep(1.1)

@dataclass
class Budget:
    remaining:int=0
    pending:bool=False
    used:int=0
    kind:str='blue'

    def refill(self,record):
        if self.pending or self.remaining<=0 or self.kind not in ('blue','copper'):
            raise RuntimeError('重进果实预算不足、类型错误或前次补体尚未核实')
        im=checked('header')
        if not seen(im,self.kind):
            guard()
            o.adb(f'shell:input swipe {im.width//2} {round(im.height*.71)} {im.width//2} {round(im.height*.21)} 520')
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
