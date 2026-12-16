"""Local reference matching for the CN 16:9 Grand Duel layout. No general map fallback."""
from pathlib import Path
import time,json
from PIL import Image,ImageChops,ImageStat
import observer as o

# Coordinates on a normalized client image, excluding the emulator title bar.
# Multiple crops keep player names, AP and varying rewards out of the references.
STEPS={
 'loot': ([(64,18,254,56),(694,446,918,492)],(801,468)),
 'exit': ([(280,61,648,126),(235,404,408,439),(535,404,695,439)],(320,424)),
 'quest': ([(454,117,720,206),(724,117,883,160)],(658,166)),
 'confirm': ([(288,58,665,104),(510,384,715,436)],(609,412)),
 'support': ([(748,2,926,55),(35,146,153,269),(159,163,274,268),(295,208,552,268)],(424,224)),
}
BASE=Path(__file__).resolve().parent/'routes'

def normalized(im):
    if abs(im.width/im.height-16/9)>.01: raise ValueError('只支持横屏16:9')
    return im.convert('RGB').resize((932,524))

def directory(name):
    import re
    if not re.fullmatch(r'[\w-]{1,48}',name): raise ValueError('路线名只用文字、数字、下划线或短横线')
    return BASE/name

def teach(name,step):
    path=directory(name)
    path.mkdir(parents=True,exist_ok=True)
    im=normalized(o.frame())
    rects,tap=STEPS[step]
    preview=Image.new('RGB',(max(r-l for l,t,r,b in rects),sum(b-t for l,t,r,b in rects)))
    y=0
    for rect in rects:
        crop=im.crop(rect)
        preview.paste(crop,(0,y))
        y+=crop.height
    preview.save(path/f'{step}-preview.png')
    print('检查裁剪图确实含对应页面标识、目标名称和按钮后再保存',path/f'{step}-preview.png')
    if step=='quest': print('仅支持剑冠Ⅶ处于列表最下方、该关卡在画面上部的实测布局')
    if input('确认这是指定目标且布局正确，输入 SAVE > ')!='SAVE': return
    for i,rect in enumerate(rects): im.crop(rect).save(path/f'{step}-{i}.png')

def load(name):
    path=directory(name)
    refs={}
    for step,(rects,_) in STEPS.items():
        refs[step]=[]
        for i,rect in enumerate(rects):
            with Image.open(path/f'{step}-{i}.png') as im:
                refs[step].append(im.convert('RGB'))
    return refs

def matches(im,step,refs):
    frame=normalized(im)
    rects=STEPS[step][0]
    if len(rects)!=len(refs[step]): return False
    for rect,ref in zip(rects,refs[step]):
        delta=ImageChops.difference(frame.crop(rect),ref)
        if max(ImageStat.Stat(delta).mean)>5: return False
        # A different Roman numeral can occupy only a few pixels.
        if step in ('quest','confirm') and sum(delta.convert('L').histogram()[65:])>22: return False
    return True

def advance(refs):
    for step,(_,tap) in STEPS.items():
        until=time.monotonic()+25
        while time.monotonic()<until:
            im=o.frame()
            if matches(im,step,refs):
                time.sleep(.45)
                fresh=o.frame()
                if im.size==fresh.size and matches(fresh,step,refs):
                    if not o.foreground() or o.observe()[0]!='alive': raise RuntimeError('前台或BBC变化')
                    if o.button(o.observe()[2])[0]!='idle': raise RuntimeError('BBC 未空闲')
                    x,y=tap
                    o.adb(f'shell:input tap {round(x*im.width/932)} {round(y*im.height/524)}')
                    time.sleep(1.4)
                    break
            time.sleep(.7)
        else:
            raise RuntimeError(f'{step} 未匹配，停留现场。请手动核对关卡或助战，不自动选择其他目标')

