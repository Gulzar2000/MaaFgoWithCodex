"""Local reference matching for the CN 16:9 Grand Duel layout. No general map fallback."""
from functools import lru_cache
from pathlib import Path
import time
import refill
from maa_paths import RESOURCES
from PIL import Image,ImageChops,ImageStat
import observer as o
import _shared

_shared.ensure()
from bbc_shared.viewport import BlankFrame, infer_viewport_pil, normalize_pil

# Coordinates on a normalized client image, excluding the emulator title bar.
# Multiple crops keep player names, AP and varying rewards out of the references.
STEPS={
 'loot': ([(64,18,254,56),(694,446,918,492)],(801,468)),
 'exit': ([(280,61,648,126),(235,404,408,439),(535,404,695,439)],(320,424)),
 'quest': ([(454,117,720,206),(724,117,883,160)],(658,166)),
 'confirm': ([(288,58,665,104),(510,384,715,436)],(609,412)),
 'support': ([(748,2,926,55),(35,146,153,269),(159,166,275,267),(296,211,501,262)],(424,224)),
}
BASE=Path(__file__).resolve().parent/'routes'

def normalized(im):
    return normalize_pil(im,(932,524))[0]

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
    if step=='quest': print('请检查关卡全名与难度，当前支持画面上部的冠位战布局')
    if input('确认这是指定目标且布局正确，输入 SAVE > ')!='SAVE': return
    for i,rect in enumerate(rects): im.crop(rect).save(path/f'{step}-{i}.png')

def load(name, *, allow_direct=False):
    path=directory(name)
    if (path/'raid-map.png').exists():
        import raid_entry
        return raid_entry.load(path)
    refs={}
    for step,(rects,_) in STEPS.items():
        # Daily quests can go straight from a verified map entry to support.
        if allow_direct and step=='confirm' and not (path/'confirm-0.png').exists():
            refs[step]=[]
            continue
        refs[step]=[]
        for i,rect in enumerate(rects):
            with Image.open(path/f'{step}-{i}.png') as im:
                refs[step].append(im.convert('RGB'))
                l,t,r,b=rect
                if im.size!=(r-l,b-t): raise ValueError(f'{step} 参考图尺寸变化，需重新录制')
    return refs

def matches(im,step,refs,offset=0):
    try:
        frame=normalized(im)
    except (BlankFrame,ValueError):
        return False
    rects=STEPS[step][0]
    if len(rects)!=len(refs[step]): return False
    for i,(rect,ref) in enumerate(zip(rects,refs[step])):
        if step=='support' and i:
            l,t,r,b=rect
            rect=l,t+offset,r,b+offset
        if ref.size!=(rect[2]-rect[0],rect[3]-rect[1]): return False
        delta=ImageChops.difference(frame.crop(rect),ref)
        if step=='quest':
            # Keep the complete name and numeral across both crops. AP color,
            # inventory, animated reward and clear counter can change.
            delta=delta.crop((0,0,ref.width,39 if i==0 else 31))
        if max(ImageStat.Stat(delta).mean)>5:
            if step=='loot':
                # Semi-transparent loot header/button backgrounds vary by quest.
                import cv2,numpy as np
                g_frame=cv2.cvtColor(np.asarray(frame.crop(rect)),cv2.COLOR_RGB2GRAY)
                g_ref=cv2.cvtColor(np.asarray(ref),cv2.COLOR_RGB2GRAY)
                score=float(cv2.matchTemplate(g_frame,g_ref,cv2.TM_CCOEFF_NORMED)[0,0])
                if score>=0.85:
                    continue
            return False
        # A different Roman numeral can occupy only a few pixels.
        if step in ('quest','confirm') and sum(delta.convert('L').histogram()[65:])>22: return False
    return True

def _bgr(im):
    import numpy as np
    return np.asarray(normalize_pil(im,(1280,720))[0])[:,:,::-1]

def temporary_support(im,refs):
    from bbc_shared.cn_profile import first_support_button
    if not support_page(normalized(im),refs): return None
    button=first_support_button(_bgr(im))
    if button:
        # Tap the portrait, not the button that opens Grand details.
        return (92,round((button[1]+42)*524/720))

def return_to_support(batch,refs,check=lambda:None):
    from bbc_shared.cn_profile import support_badges
    from catalog import slot_centre
    slots=[i for i,sid in enumerate(batch['ids'],1) if not sid]
    if len(slots)!=1: raise RuntimeError('计划助战位置不唯一')
    for _ in range(2):
        check()
        im=o.frame()
        if not formation(im) or support_badges(_bgr(im))!=slots:
            raise RuntimeError('编队确认页或助战位置不符，禁止启动 BBC')
        time.sleep(.3)
    x,y=infer_viewport_pil(im).map_point(*slot_centre(slots[0]),1280,720)
    refill.guard()
    check()
    o.adb(f'shell:input tap {x} {y}')
    until=time.monotonic()+16
    hits=0
    while time.monotonic()<until:
        time.sleep(.4)
        check()
        try:
            hits=hits+1 if support_page(normalized(o.frame()),refs) else 0
        except BlankFrame:
            hits=0
        if hits==2:
            refill.guard()
            check()
            print('已返回助战页，交给 BBC 按当前设置选择正式助战。',flush=True)
            return
    raise RuntimeError('未确认返回助战选择页，禁止启动 BBC')

def target(im,step,refs):
    if step=='support' and refs.get('bbc_support'):
        return temporary_support(im,refs)
    if 'raid' in refs and step in ('quest','support'):
        import raid_entry
        return raid_entry.target(normalized(im),step,refs['raid'])
    x,y=STEPS[step][1]
    if step!='support': return (x,y) if matches(im,step,refs) else None
    import cv2,numpy as np
    try:
        frame=normalized(im)
    except (BlankFrame,ValueError):
        return None
    if not support_page(frame,refs): return None
    # Locate portrait at any fully visible row, then check all three cards,
    # servant name and NP in that same row. No fallback to a different unit.
    l,t,r,b=STEPS['support'][0][1]
    strip=np.asarray(frame.crop((l,136,r,519)))
    scores=cv2.matchTemplate(strip,np.asarray(refs['support'][1]),cv2.TM_SQDIFF)
    for row in scores[:,0].argsort()[:4]:
        dy=int(row)+136-t
        if matches(frame,step,refs,dy): return x,y+dy
    return None

def support_page(frame,refs):
    header=frame.crop(STEPS['support'][0][0])
    return max(ImageStat.Stat(ImageChops.difference(header,refs['support'][0])).mean)<=5

@lru_cache(maxsize=4)
def _formation_template(name):
    import numpy as np
    with Image.open(RESOURCES/'cn/image/battle'/f'{name}.png') as file:
        return np.asarray(file.convert('RGB'))

def formation(im):
    import cv2,numpy as np
    try:
        frame=np.asarray(normalize_pil(im,(1280,720))[0])
    except (BlankFrame,ValueError):
        return False
    for name,x in [('配置变更',194),('开始任务',1101)]:
        template=_formation_template(name)
        region=frame[632:720,x-15:x+template.shape[1]+15]
        if cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED).max()<.85: return False
    return True

FRIEND_BOXES = {
    'prompt': (326,119,606,179),
    'end': (177,427,304,469),
    'request': (589,426,766,470),
}

@lru_cache(None)
def _friend_crop(key):
    with Image.open(Path(__file__).with_name('friend_ui')/(key+'.png')) as src:
        return src.convert('RGB')

def friend_prompt(frame):
    """Normalized CN results screen. Never use the changing player card."""
    for key,box in FRIEND_BOXES.items():
        delta=ImageChops.difference(frame.crop(box),_friend_crop(key))
        if max(ImageStat.Stat(delta).mean)>10 or sum(delta.convert('L').histogram()[70:])>100:
            return False
    return True

def decline_friend(im,check=lambda:None):
    if not friend_prompt(normalized(im)):
        return False
    time.sleep(.45)
    check()
    fresh=o.frame()
    if fresh.size!=im.size or not friend_prompt(normalized(fresh)):
        return False
    check()
    refill.guard()
    x,y=infer_viewport_pil(fresh).map_point(240,448,932,524)
    o.adb(f'shell:input tap {x} {y}')
    print('结算后好友申请页已点击左侧「结束」',flush=True)
    return True

def advance(refs,budget=None,record=None,*,start='loot',stop_before_confirm=False,sell_unlocked=False,check=lambda:None):
    budget=budget if budget is not None else refill.Budget()
    if budget.pending: raise RuntimeError('上次补体结果不明')
    if budget.remaining and record is None: raise ValueError('缺少补体记录')
    if start not in ('loot','exit','quest','support'): raise ValueError(start)
    declined=False
    for step in list(STEPS)[list(STEPS).index(start):]:
        until=time.monotonic()+25
        scrolls=0
        while time.monotonic()<until:
            check()
            im=o.frame()
            try:
                norm=normalized(im)
            except BlankFrame:
                time.sleep(.3)
                continue
            if step in ('exit','quest') and not declined and friend_prompt(norm):
                try:
                    declined=decline_friend(im,check)
                except BlankFrame:
                    continue
                if declined:
                    until=time.monotonic()+25
                    time.sleep(1.4)
                continue
            if step=='exit' and declined and target(im,'quest',refs):
                # Some battles return straight to the list. Quest selection
                # still requires its own two matching observations.
                break
            if sell_unlocked:
                import burn
                if burn.overflow(im):
                    import bbc
                    burn.clean(bbc.state()[2],record)
                    try:
                        return advance(refs,budget,record,start='quest',stop_before_confirm=stop_before_confirm,check=check)
                    except Exception as exc:
                        raise burn.BurnError(f'变还后未能重进原关：{exc}') from exc
            if step=='confirm' and not refs[step] and support_page(norm,refs):
                time.sleep(.45)
                try:
                    fresh_norm=normalized(o.frame())
                except BlankFrame:
                    time.sleep(.3)
                    continue
                if support_page(fresh_norm,refs):
                    refill.guard()
                    budget.finish(record)
                    break
                continue
            selected=target(im,step,refs)
            if step=='quest' and not selected and 'raid' in refs:
                import raid_entry
                point=raid_entry.target(norm,'map',refs['raid'])
                if point:
                    time.sleep(.5)
                    fresh=o.frame()
                    if raid_entry.target(normalized(fresh),'map',refs['raid'])==point:
                        refill.guard()
                        x,y=infer_viewport_pil(fresh).map_point(*point,932,524)
                        check()
                        o.adb(f'shell:input tap {x} {y}')
                        time.sleep(1.5)
                    continue
            if step=='support' and not refs.get('bbc_support') and not selected and support_page(norm,refs):
                time.sleep(.6)
                fresh=o.frame()
                try:
                    fresh_norm=normalized(fresh)
                except BlankFrame:
                    time.sleep(.3)
                    continue
                if target(fresh,step,refs) or not support_page(fresh_norm,refs): continue
                if scrolls>=5: raise RuntimeError('助战列表未找到指定从者与礼装，保留现场')
                refill.guard()
                vp=infer_viewport_pil(fresh)
                sx,sy1=vp.map_point(466,round(524*.81),932,524)
                _,sy2=vp.map_point(466,round(524*.5),932,524)
                check()
                o.adb(f'shell:input swipe {sx} {sy1} {sx} {sy2} 620')
                scrolls+=1
                time.sleep(1.2)
                continue
            if step=='confirm' and not selected and refill.seen(im,'header'):
                check()
                budget.refill(record)
                until=time.monotonic()+25
                continue
            if selected:
                time.sleep(.45)
                fresh=o.frame()
                try:
                    vp=infer_viewport_pil(fresh)
                except BlankFrame:
                    time.sleep(.3)
                    continue
                if im.size==fresh.size and target(fresh,step,refs)==selected:
                    refill.guard()
                    if step=='confirm':
                        budget.finish(record)
                        if stop_before_confirm: return
                    x,y=selected
                    px,py=vp.map_point(x,y,932,524)
                    check()
                    o.adb(f'shell:input tap {px} {py}')
                    time.sleep(1.4)
                    break
            time.sleep(.7)
        else:
            raise RuntimeError(f'{step} 未匹配，停留现场。请手动核对关卡或助战，不自动选择其他目标')
    until=time.monotonic()+18
    while time.monotonic()<until:
        check()
        if formation(o.frame()):
            refill.guard()
            print('重进已到队伍确认页，本次累计使用',budget.kind,budget.used)
            return
        time.sleep(.6)
    raise RuntimeError('选助战后未回到队伍确认页，停止')

