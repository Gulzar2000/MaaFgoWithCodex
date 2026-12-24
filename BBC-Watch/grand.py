"""CN grand CE editor. All coordinates use the 1280x720 Maa frame."""
from pathlib import Path
import time
import cv2
import numpy as np

ROOT=Path(__file__).parent/'grand_ui'
COLUMNS=('normal','bond','reward')
CENTERS=(390,640,890)
MARKS={'popup':(466,95),'choose':(1058,278),'commit':(1090,648),'edit':(525,618),
       'filtered':(925,114),'reset':(118,614),'apply':(955,614),
       'normal':(659,2),'reward':(659,2),
       'ce_detail_title':(1111,63),'ce_detail_info':(813,117)}

def match(area,template):
    if any(x<y for x,y in zip(area.shape,template.shape)): return -1,None
    _,score,_,pos=cv2.minMaxLoc(cv2.matchTemplate(area,template,cv2.TM_CCOEFF_NORMED))
    return score,pos

def card(image,template):
    best=(0,None)
    for width in (147,111,132,96,166):
        scaled=cv2.resize(template,(width,round(width*template.shape[0]/template.shape[1])))
        crop=scaled[10:-14,9:-9]
        scores=cv2.matchTemplate(image[362:679,70:1220],crop,cv2.TM_CCOEFF_NORMED)
        _,score,_,pos=cv2.minMaxLoc(scores)
        if score>=.90:
            # Prefer earlier copies in display order for near-identical scores.
            ys,xs=np.where(scores>=max(.90,score-.015))
            j=min(range(len(xs)),key=lambda k:(ys[k]//12,xs[k]))
            pos=int(xs[j]),int(ys[j])
        if score>best[0]:
            best=score,(79+pos[0]+crop.shape[1]//2,372+pos[1]+crop.shape[0]//2)
    if best[0]<.90:
        # The two-line equipped label covers the centre. Only nominate a
        # preview when the strip below the level and the wider crop agree.
        for width in (147,111,132,96,166):
            scaled=cv2.resize(template,(width,round(width*template.shape[0]/template.shape[1])))
            band=scaled[4:round(len(scaled)*.40),9:-9]
            score,(x,y)=match(image[362:679,70:1220],band)
            if score<.95: continue
            x+=70
            y+=358
            pt=(x+band.shape[1]//2,y+len(scaled)//2)
            if best[0]>=.70 and max(abs(a-b) for a,b in zip(pt,best[1]))<=10:
                return score,pt
    return best

def preview(image,team):
    return match(image[299:350,71:232],cv2.resize(team,(128,72))[22:-14,8:-8])[0]>.88

def yellow(im):
    return cv2.inRange(cv2.cvtColor(im,cv2.COLOR_BGR2HSV),(18,70,175),(40,255,255))

class Editor:
    def __init__(self,a,targets):
        if len(targets)!=3: raise ValueError('冠位槽目标须为 3 项')
        self.a=a
        # Always ignore and protect the middle fixed bond CE slot (index 1).
        self.targets=[targets[0],None,targets[2]]
        self.marks={}
        for key in [*MARKS,'star']:
            self.marks[key]=cv2.imdecode(np.fromfile(ROOT/(key+'.png'),np.uint8),1)
        self.faces={}
        for i in (0,2):
            t=self.targets[i]
            if t:
                for kind in ('list','team'):
                    face=a._load_equip_template(t['id'],getattr(a,'equip_'+kind+'_dirs'),kind)
                    if not face: raise ValueError(f'冠位礼装缺少 {kind} 图标 {t}')
                    self.faces[i,kind]=face[1]

    def _protect_fixed(self,im,original):
        x=CENTERS[1]
        region=np.s_[271:346,x-85:x+85]
        if cv2.absdiff(im[region],original[region]).mean()>6:
            raise RuntimeError('中间固定羁绊礼装槽发生变化，停止提交')

    def marked(self,im,key):
        x,y=MARKS[key]
        tpl=self.marks[key]
        h,w=tpl.shape[:2]
        return match(im[y:y+h,x:x+w],tpl)[0]>.92

    def right(self,im,i):
        t=self.targets[i]
        if not t: return True
        x=CENTERS[i]
        face=self.faces[i,'team'][12:-22,8:-8]
        if match(im[265:355,x-95:x+95],face)[0]<.87: return False
        return not t['mlb'] or match(yellow(im[319:353,x+62:x+95]),yellow(self.marks['star']))[0]>.78

    def read(self,key):
        im=self.a._shot()
        if im is None or im.shape[:2]!=(720,1280) or not self.marked(im,key):
            raise RuntimeError('冠位界面不符 '+key)
        return im

    def click(self,x,y,*,page=None):
        import bbc
        if bbc.state()[0]!='idle' or not bbc.o.foreground(): raise RuntimeError('游戏或 BBC 状态变化')
        if page is not None:
            self.read(page)
        elif y>=645 and not self.marked(self.read('edit'),'commit'):
            raise RuntimeError('最终决定按钮已变化')
        if not self.a.controller.post_click(x,y).wait().succeeded: raise RuntimeError('点击失败')
        time.sleep(1)

    def replace(self,i):
        if i==1: raise RuntimeError('禁止访问中间固定羁绊礼装槽')
        self.read('popup')
        self.click(CENTERS[i],308)
        key=COLUMNS[i]
        im=self.read(key)
        if card(im,self.faces[i,'list'])[0]<.90:
            if i==0:
                from maa_paths import RESOURCES
                info=self.a._get_equip_info(self.targets[i]['id']) or {}
                tag=info.get('filter_tag')
                tpl=RESOURCES/'cn/image/EquipFaces/礼装类别筛选项'/f'{tag}.png'
                self.click(970,130,page=key)
                self.click(225,635,page='reset')
                if tag and tpl.is_file():
                    self.read('apply')
                    if not self.a.controller.post_swipe(640,155,640,550,320).wait().succeeded:
                        raise RuntimeError('礼装筛选回顶失败')
                    time.sleep(1.2)
                    marker=cv2.imdecode(np.fromfile(tpl,np.uint8),1)
                    score,pt=match(self.read('apply')[328:524,255:1025],marker)
                    if score>.90:
                        self.click(255+pt[0]+marker.shape[1]//2,328+pt[1]+marker.shape[0]//2,page='apply')
                self.click(1050,635,page='apply')
                self.read(key)
            elif self.marked(im,'filtered') and im[114:144,925:1016,2].mean()>150:
                self.click(970,130)
                self.read('reset')
                self.click(225,635)
                self.read('apply')
                self.click(1050,635)
                self.read(key)
            if not self.a.controller.post_swipe(610,400,610,685,160).wait().succeeded:
                raise RuntimeError('礼装回顶失败')
            time.sleep(1.5)
        for turn in range(14):
            im=self.read(key)
            score,pt=card(im,self.faces[i,'list'])
            if score>=.90:
                score2,p2=card(self.read(key),self.faces[i,'list'])
                if score2<.90 or max(abs(x-y) for x,y in zip(pt,p2))>2:
                    raise RuntimeError('礼装列表未静止')
                self.click(*p2,page=key)
                im=self.read(key)
                if not self.marked(im,'choose') or not preview(im,self.faces[i,'team']):
                    raise RuntimeError('冠位礼装预览不符')
                self.click(1135,303)
                if not self.right(self.read('popup'),i): raise RuntimeError('礼装或满破状态不符')
                return
            if turn==13: break
            if not self.a.controller.post_swipe(616,640,616,510,620).wait().succeeded:
                raise RuntimeError('礼装翻页失败')
            time.sleep(.9)
        raise RuntimeError('当前礼装筛选下未找到 '+str(self.targets[i]))

    def open_popup(self,slot):
        for _ in range(5):
            if not self.a._on_formation_confirm_page():
                raise RuntimeError('需要队伍确认页')
            self.click(*self.a._equip_slot_center(slot))
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                im=self.a._shot()
                if self.marked(im,'popup'):
                    return im
                # Tapping the confirmation card during the bond CE slide
                # opens its details instead of the three-slot editor.
                if self.marked(im,'ce_detail_title') and self.marked(im,'ce_detail_info'):
                    self.click(38,42,page='ce_detail_info')
                    time.sleep(.9)
                    break
                time.sleep(.3)
            else:
                if not self.a._on_formation_confirm_page():
                    break
        raise RuntimeError('未能打开三槽冠位礼装界面')

    def run(self,slot,change=True):
        original=self.open_popup(slot)
        changed=False
        for i in (0,2):
            t=self.targets[i]
            if t and not self.right(self.read('popup'),i):
                if not change: raise RuntimeError('冠位礼装未通过复核 '+str(t))
                self.replace(i)
                self._protect_fixed(self.read('popup'),original)
                changed=True
        for _ in range(2):
            im=self.read('popup')
            if not all(self.right(im,i) for i in (0,2)): raise RuntimeError('三格礼装复核失败')
            for i,x in enumerate(CENTERS):
                if self.targets[i]: continue
                if i==1:
                    self._protect_fixed(im,original)
                    continue
                region=np.s_[271:346,x-85:x+85]
                if cv2.absdiff(im[region],original[region]).mean()>6:
                    raise RuntimeError('未指定的冠位礼装发生变化，停止提交')
        if not changed:
            self.click(440,560)
            if not self.a._on_formation_confirm_page(): raise RuntimeError('关闭礼装弹窗失败')
            print('冠位礼装无需更改',self.targets)
            return False
        self.click(838,560)
        # This coordinate is also Start on a different page. Require both edit markers.
        for _ in range(2):
            if not self.marked(self.read('edit'),'commit') or self.a._on_formation_confirm_page():
                raise RuntimeError('未确认编队编辑决定按钮')
        self.click(1160,674)
        if not self.a._on_formation_confirm_page(): raise RuntimeError('未回到队伍确认页')
        self.run(slot,change=False)
        print('冠位礼装已核对',self.targets)
        return True
