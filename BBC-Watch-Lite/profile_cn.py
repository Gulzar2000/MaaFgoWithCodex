"""根据国服 1280×720 界面提取的数值特征。坐标用于经过裁切的逻辑画布。"""
from __future__ import annotations
import json
from functools import lru_cache
from config_store import asset
from adb_viewport import vision
from vision import cut

GRAND_POINTS={"normal":[390/1279,310/719],"fixed":[640/1279,310/719],"extra":[890/1279,310/719]}
GRAND_BOXES={"normal":(296,268,188,85),"fixed":(546,268,188,85),"extra":(796,268,188,85)}
# 标题、三个槽名、决定按钮。中间卡片图样随从者变化，不能当作共用锚点。
BANDS={"title":(527,97,225,40),"left":(333,235,118,30),"middle":(580,235,120,30),
       "right":(806,235,169,30),"apply":(799,543,83,40),"team":(1044,6,226,57),
       "support":(116,179,103,32),"edit":(194,656,58,46)}

@lru_cache(maxsize=1)
def data(): return json.loads(asset("cn_signatures.json"))

def features(im,box):
    cv,np=vision()
    a=cv.cvtColor(cut(im,box),cv.COLOR_BGR2GRAY)
    a=cv.resize(a,(44,12),interpolation=cv.INTER_AREA).astype(np.float32)
    a=(a-a.mean())/max(8.,float(a.std()))
    return (np.clip(a,-3.9,3.9)*30).round().astype("int8")

@lru_cache(maxsize=32)
def reference(key):
    _,np=vision()
    target=np.asarray(data()[key],np.float32).ravel()
    return target,np.linalg.norm(target)

def scores(im,keys):
    cv,np=vision()
    vals={}
    for k in keys:
        a=features(im,BANDS[k]).astype(np.float32).ravel()
        b,norm=reference(k)
        denom=float(np.linalg.norm(a)*norm)
        vals[k]=float(a@b)/denom if denom>0 else 0.
    return vals

def is_grand(im):
    if scores(im,["title"])["title"]<.83: return False
    return min(scores(im,("left","middle","right","apply")).values())>.81

def is_confirm(im):
    return min(scores(im,("team","edit")).values())>.84

def support_one(im):
    return scores(im,("support",))["support"]>.84

def support_badges(im):
    """在各编队卡面相同的相对区域查找 +助战 标记，不依据从者姓名。"""
    from catalog import X
    cv,np=vision()
    x,y,w,h=BANDS["support"]
    ref,norm=reference("support")
    out=[]
    for i,left in enumerate(X,1):
        a=features(im,(left+x-X[0],y,w,h)).astype(np.float32).ravel()
        if float(a@ref)/max(1.,float(np.linalg.norm(a)*norm))>.86:
            out.append(i)
    return out

BANDS.update({"support_heading":(1038,6,231,56),"support_bar":(741,101,137,56)})

def is_support(im):
    return min(scores(im,("support_heading","support_bar")).values())>.82

@lru_cache(maxsize=1)
def _support_icon():
    cv,np=vision()
    src=np.array(data()["support_button"],dtype=np.uint8)
    return src

def first_support_button(im):
    # 仅从首行查找编入确认，不在首行消失时改选第二行。
    from vision import match
    if not is_support(im):return None
    cv,np=vision()
    area=cv.cvtColor(cut(im,(1050,175,163,158)),cv.COLOR_BGR2GRAY)
    score,offset=match(area,_support_icon(),(0,0,163,158))
    pt=offset[0]+1050,offset[1]+175
    if score<.84 or not (1100<=pt[0]<=1170 and 204<=pt[1]<=303):return None
    b,g,r=im[pt[1]-18:pt[1]+18,pt[0]-39:pt[0]+39].mean(axis=(0,1))
    if b-r<35 or b<112: return None
    return pt

@lru_cache(maxsize=1)
def star_template():
    cv,np=vision()
    return np.array(data()["star"],dtype=np.uint8)

def equip_star(im,box):
    from vision import match
    x,y,w,h=box
    x0,y0=x+w-14,y+h-16
    score,(cx,cy)=match(im,star_template(),(x0-12,y0-12,25,25))
    b,g,r=im[cy-3:cy+3,cx-3:cx+3].mean(axis=(0,1))
    return bool(score>.64 and abs(cx-x0)<=3 and abs(cy-y0)<=3 and min(g,r)>211 and min(g,r)-b>48)

BANDS.update({'equipment': (1051, 274, 161, 58), 'member': (1040, 7, 230, 57), 'report': (962, 6, 315, 57), 'sorting': (1042, 106, 162, 47), 'clear': (112, 530, 83, 30)})

def list_type(im):
    anchors=scores(im,("equipment","member","report"))
    if anchors["member"]>.84 and anchors["equipment"]<.75: return "servant"
    if anchors["equipment"]>.82 or anchors["report"]>.86: return "equip"
    return ""

def identify(im):
    if is_grand(im): return "冠位三礼装弹窗"
    if is_confirm(im): return "队伍确认页"
    if is_support(im):return "助战选择页"
    return {"servant":"队员选择页","equip":"礼装选择页","":"未识别，请检查画面"}[list_type(im)]
