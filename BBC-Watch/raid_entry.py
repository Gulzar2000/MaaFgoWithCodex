"""CN final raid. Match the map label, exact raid title and support cards."""
import cv2
import numpy as np
from PIL import Image

def result_page(im,path):
    frame=np.asarray(im.convert('RGB').resize((960,540)))
    for page,boxes in [('lb-bond',[(492,241,739,279),(506,302,565,321)]),
                       ('lbexp',[(506,155,663,196),(515,299,680,338)])]:
        for i,(x,y,r,b) in enumerate(boxes):
            with Image.open(path/f'{page}{i}.png') as ref:
                score=cv2.matchTemplate(frame[y-3:b+3,x-3:r+3],np.asarray(ref.convert('RGB')),cv2.TM_CCOEFF_NORMED)
            if score.max()<.88: break
        else: return page

def finish_bond(path,refs,check):
    """Only advance identified reward pages, never the next battle."""
    import time,bbc,route,observer as o,refill
    if bbc.read_remaining_count()!=1 or not bbc.dismiss_stop_dialog():
        raise RuntimeError('羁绊结算次数或 BBC 状态异常')
    deadline=time.monotonic()+35
    seen=False
    while time.monotonic()<deadline:
        check()
        im=o.frame()
        if seen and route.matches(im,'loot',refs):
            return
        page=result_page(im,path)
        if page and (seen or page=='lb-bond'):
            time.sleep(.4)
            fresh=o.frame()
            if fresh.size==im.size and result_page(fresh,path)==page:
                check()
                refill.guard()
                if bbc.read_remaining_count()!=1: raise RuntimeError('计数已变化')
                seen=True
                o.adb(f'shell:input tap {im.width//2} {im.height*89//100}')
                time.sleep(1.7)
                continue
        time.sleep(.5)
    raise RuntimeError('羁绊结算未确认到达战利品页，禁止重跑末局')

def load(path):
    def read(name):
        with Image.open(path/(name+'.png')) as src:
            return src.convert('RGB')
    return dict(loot=[read('loot-0'),read('loot-1')],
                exit=[read('exit-'+str(i)) for i in range(3)],confirm=[],
                support=[read('support-0')],
                raid={key:np.array(read('raid-'+key)) for key in
                      ('map','title','node','enemy','cards','portrait','name','back','header','header_support','cards_alt')
                      if key!='cards_alt' or (path/'raid-cards_alt.png').is_file()})

def target(frame,step,refs):
    im=np.asarray(frame)
    def locate(box,key,minimum=.93):
        x,y,r,b=box
        scores=cv2.matchTemplate(im[y:b,x:r],refs[key],cv2.TM_CCOEFF_NORMED)
        _,score,_,(u,v)=cv2.minMaxLoc(scores)
        return (x+u,y+v) if score>=minimum else None
    if step=='map':
        if not locate((0,0,128,62),'back') or not locate((475,0,932,65),'header'): return
        found=locate((150,90,890,464),'map',.96)
        if found:
            x,y=found
            return x+70,y-55
    elif step=='quest':
        if not locate((174,332,341,371),'node',.96): return
        found=locate((550,80,811,472),'title',.94)
        if found:
            x,y=found
            if locate((x+276,y+17,x+337,y+57),'enemy'):
                return x+55,y+27
    elif step=='support':
        if not locate((742,0,932,60),'header_support',.9): return
        for key in ('cards','cards_alt'):
            if key not in refs: continue
            scores=cv2.matchTemplate(im[140:522,157:279],refs[key],cv2.TM_CCOEFF_NORMED)
            for i in np.flatnonzero(scores.max(axis=1)>.91):
                y=int(i)+140
                if locate((35,y+3,150,y+76),'portrait',.88) and locate((338,y+34,415,y+72),'name',.9):
                    return 403,y+56
