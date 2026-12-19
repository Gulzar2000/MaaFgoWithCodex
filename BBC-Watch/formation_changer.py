"""只在 BBC 空闲时操作。识别不到、复核不一致和重复候选均中止。"""
from __future__ import annotations
import time
from formation_matcher import Maa
from profile_cn import list_type,GRAND_POINTS,GRAND_BOXES,is_grand,is_confirm,support_badges,equip_star,is_support,first_support_button
from adb_viewport import BlankFrame,vision
from catalog import Catalog,servant_box,equip_box,slot_centre
from vision import match,cut,centre,box_at,validate_grand

CONF="battle/配置变更.png"
EDIT="battle/编队决定.png"
GRAND="battle/冠位助战礼装编辑弹窗.png"
SUP="助战选择界面标记.png"
FIRST="support/助战编入确认.png"
TAG="battle/助战标记.png"
APPLY="EquipFaces/礼装决定.png"
SECOND="决定.png"
REPEAT="battle/连续出击_继续.png"
CLOSE="close_botton.png"
ZOOM=tuple(f"整理礼物盒/图标缩放按钮{i}.png" for i in "大中小")
TEA="battle/teapot/"

def template_set(segments):
    common=(CONF,EDIT,SUP,FIRST,TAG,APPLY,SECOND,REPEAT,CLOSE,*ZOOM)
    return common+((GRAND,) if any(seg.grand_slots for seg in segments) else ())

def support_page(im,view):
    return is_support(im) or bool(view.locate(im,SUP,(900,0,380,90),.85))

def support_target(im,view):
    if not support_page(im,view): return None
    local=first_support_button(im)
    maa=view.locate(im,FIRST,(1020,165,195,187),.85,top=True)
    if local and maa and max(abs(a-b) for a,b in zip(local,maa))>30:
        return None
    # 冠位战的“助战编入确认”只打开详情。用它定位，点击同一行的头像。
    button=local or maa
    if not button or not (1100<=button[0]<=1170 and 204<=button[1]<=303):
        return None
    return (127,button[1]+42)

class InventoryFull(Exception): pass
class Halt(RuntimeError): pass

class FormationChanger:
    def __init__(self,c,device,view,log=print,cancel=None):
        self.c,self.d,self.v,self.log,self.cancel=c,device,view,log,cancel
        self.cat=Catalog(c,view)
        self.maa=Maa(c)
        self.targets={}
        self.support_slot=1

    def preflight(self,segments):
        self.v.require("entry",self.c["entry"])
        if not self.c["entry"]: raise Halt("请取进本点。")
        self.maa.self_test()
        for name in template_set(segments):
            self.v.find(name)
        for name in ("礼装筛重置","礼装筛点满破","礼装筛点决定","卸下当前礼装"):
            if not any(self.v.find(path,False) is not None for path in self.maa.template(name)):
                raise Halt(f"找不到「{name}」的本地图片。")
        for seg in segments:
            for m in seg.members:
                self.targets[m]=self.cat.check(m)
        self.log("已核对本次排班的本地 ID、礼装、形象与模板。")

    def frame(self):
        if self.cancel and self.cancel.is_set(): raise Halt("已请求停止。")
        im=self.d.shot()
        if self.v.marked(im,"full"): raise InventoryFull()
        if self.v.locate(im,"断网重连.png"): raise Halt("出现断网提示，已停止。")
        return im

    def wait(self,fn,label,timeout=9):
        deadline=time.monotonic()+timeout
        previous=None
        while time.monotonic()<deadline:
            try:
                im=self.frame()
            except BlankFrame:
                previous=None
                time.sleep(.25)
                continue
            current=fn(im)
            if current and current==previous: return im,current
            previous=current
            time.sleep(.25)
        raise Halt(f"未能连续两次确认「{label}」，停止点击。")

    def page(self,im):
        loc=self.v.locate
        if is_grand(im): return "grand"
        if loc(im,GRAND,threshold=.84): raise Halt("检测到不同版本的冠位弹窗，未能确认三处槽名。")
        if is_confirm(im): return "confirm"
        if support_page(im,self.v): return "support"
        if list_type(im): return "list"
        if loc(im,SECOND,(724,583,232,101),.88): return "second"
        if loc(im,REPEAT,(700,540,310,115),.87): return "repeat"
        if any(loc(im,t,(2,598,110,122),.86) for t in ZOOM): return "list"
        if loc(im,EDIT,(1050,610,230,110),.84): return "edit"
        if loc(im,CONF,threshold=.85): return "confirm"
        if self.v.marked(im,"entry"): return "map"
        return ""

    def expect(self,*options,timeout=9):
        def probe(im):
            page=self.page(im)
            return page if page in options else None
        return self.wait(probe," / ".join(options),timeout)

    def tap(self,pos):
        if not pos: raise Halt("没有确定点击目标。")
        self.d.tap(*pos)
        time.sleep(.45)

    def enter(self):
        self.expect("map")
        self.tap(centre(self.c["entry"]))
        if "duel" in self.v.marks:
            def destination(im):
                if self.page(im)=="support": return "support"
                if self.v.marked(im,"duel"): return "duel"
            _,state=self.wait(destination,"已取样的冠位战确认或助战页",16)
            if state=="support": return
            self.tap((840,564))
        self.expect("support",timeout=16)

    def leave(self):
        if "loot" in self.v.marks:
            def destination(im):
                page=self.page(im)
                if page in ("repeat","map"): return page
                if self.v.marked(im,"loot"):
                    return self.v.locate(im,"battle/下一步.png",(930,590,350,110),.88)
            im,state=self.wait(destination,"战利品、连续出击或地图",16)
            if isinstance(state,tuple):
                self.tap(state)
                im,state=self.expect("repeat","map",timeout=16)
        else:
            im,state=self.expect("repeat","map",timeout=16)
        if state=="repeat":
            # 拒绝只凭通用关闭按钮点击。
            self.tap(self.v.locate(im,CLOSE,(130,430,550,270),.88))
            self.expect("map",timeout=16)

    def verify_support(self,im):
        hits=[p for p in range(1,7) if self.v.locate(im,TAG,servant_box(p),.79)]
        hits=sorted(set(hits).union(support_badges(im)))
        if hits!=[self.support_slot]: raise Halt(f"排班要求第 {self.support_slot} 位是唯一助战，画面识别到 {hits}。请核对游戏中的助战位置。")

    def work_page(self):
        return "confirm" if self.c["direct_edit"] else "edit"

    def return_work(self):
        im,state=self.expect("edit","confirm")
        if state=="confirm" and not self.c["direct_edit"]:
            self.tap((222,678) if is_confirm(im) else self.v.locate(im,CONF,threshold=.85))
            im,_=self.expect("edit")
        if self.page(im)!=self.work_page(): raise Halt("换人模式与当前编队页面不一致。")
        self.verify_support(im)
        return im

    def _matches(self,im,m,p):
        if self.cat.face_score(im,m,p)<.82: return False
        if m.form=="圣骑士":
            return match(im,self.v.marks["mash"][2],servant_box(p))[0]>=.91
        return True

    def _verify_member(self,m):
        return self.wait(lambda im:self.page(im)==self.work_page() and self._matches(im,m,m.slot),
                         f"位置 {m.slot} 的 {m.name}（ID {m.sid}）及战斗形象",6)[0]

    def zoom(self,im):
        area=(2,598,110,122)
        confidence=[(match(im,self.v.find(t),area)[0],t) for t in ZOOM]
        confidence.sort(reverse=True)
        if confidence[0][0]<.85 or confidence[0][0]-confidence[1][0]<.025: return None
        return confidence[0][1]

    def normalize_zoom(self,servant):
        target=self.maa.template("图标大小检测" if servant else "礼装图标大小检测")[0]
        visited=set()
        for step in range(3):
            im,current=self.wait(self.zoom,"列表缩放档位",5)
            kind=list_type(im)
            if kind and (kind=="servant")!=servant: raise Halt("当前列表类型与计划不符。")
            if current==target: return
            if step==2 or current in visited: break
            visited.add(current)
            self.tap(self.maa.point("点击缩放按钮" if servant else "礼装点击缩放按钮"))
            time.sleep(.58)
        raise Halt("缩放后未达到 MaaFgo 匹配档位，停止查找。")

    def _filter_equips(self,e):
        row=self.cat.items["equip",e.eid]
        self.expect("list")
        self.tap(self.maa.point("礼装筛点筛选按钮"))
        reset=self.maa.template("礼装筛重置")[0]
        apply=self.maa.template("礼装筛点决定")[0]
        def tap_template(path,threshold=.9):
            _,pos=self.wait(lambda im:self.v.locate(im,path,threshold=threshold),path,6)
            self.tap(pos)
        self.wait(lambda im:self.v.locate(im,apply,threshold=.85),"礼装筛选面板")
        self.tap(self.maa.point("礼装筛点顶部"))
        tap_template(reset,.86)
        tap_template(f'整理礼物盒/{row["rarity"]}星未选中.png')
        tap_template(f'EquipFaces/礼装类别筛选项/{row["filter_tag"]}.png',.92)
        if e.mlb:
            flag=self.maa.template("礼装筛点满破")[0]
            for turn in range(6):
                im=self.frame()
                if not self.v.locate(im,apply,threshold=.85): raise Halt("礼装筛选面板已消失。")
                if self.v.locate(im,flag,threshold=.89):
                    tap_template(flag,.89)
                    break
                if turn==5: raise Halt("没有确认满破筛选，停止。")
                self.d.swipe((600,560),(600,200),400)
                time.sleep(.65)
        tap_template(apply,.86)
        self.expect("list")

    def _search(self,target,is_servant):
        cv,np=vision()
        im,_=self.expect("list")
        page_kind=list_type(im)
        if page_kind and (page_kind=="servant")!=is_servant: raise Halt("选人和选礼装界面不一致。")
        if is_servant:
            templates=self.cat.portraits(target,True)
            name=f"{target.name}（ID {target.sid}）"
        else:
            template=self.cat.equip_img(target,True)
            name=target.name
            self._filter_equips(target)
        self.normalize_zoom(is_servant)
        marker=self.maa.template("图标大小检测" if is_servant else "礼装图标大小检测")[0]
        def find(im):
            if self.page(im)!="list" or self.zoom(im)!=marker: raise Halt("列表或图标大小变化，停止查卡。")
            if is_servant: return self.maa.servant_hit(im,templates)
            # 排除上方当前礼装预览。只有下方网格允许选装。
            region=(70,355,1146,360)
            score,point=match(im,template,region)
            if score<.90: return None
            return point
        self.tap(self.maa.point(("从者" if is_servant else "礼装")+"列表复位顶部"))
        for k in range(self.c["max_pages"]):
            im=self.frame()
            candidate=find(im)
            if candidate:
                time.sleep(.32)
                other=find(self.frame())
                if not other or max(abs(x-y) for x,y in zip(candidate,other))>5:
                    raise Halt(f"列表仍在移动，未点选 {name}。")
                self.tap(other)
                return
            if k+1<self.c["max_pages"]:
                self.d.swipe((600,560),(600,218 if is_servant else 404),400)
                time.sleep(.65)
        raise Halt(f"查找达到上限，未找到唯一且符合条件的 {name}。请检查筛选与满破状态。")

    def _servants(self,seg):
        # 在同一对稳定帧内核对所有未变更的槽位，任何操作后重新取图。
        im=None
        manual=[m for m in seg.members if m.manual_normal]
        if manual:
            im,_=self.expect(self.work_page())
            self.verify_support(im)
            for m in manual:
                if not self._matches(im,m,m.slot):
                    raise Halt(f"位置 {m.slot} 请先放入 {m.name} 并手动装备「其它五星」。")
                self.log(f"位置 {m.slot} 保留手动礼装，不核对礼装身份。")
        for m in seg.members:
            if im is None:
                im,_=self.expect(self.work_page())
                self.verify_support(im)
            places=[p for p in range(1,7) if p!=self.support_slot and self._matches(im,m,p)]
            if len(places)>1: raise Halt(f"ID {m.sid} 命中多个编队位置。")
            if places==[m.slot]: continue
            if m.manual_normal or any(x.slot in places for x in manual):
                raise Halt("换人涉及手动礼装位置，请先人工核对。")
            self.log(f"核对位置 {m.slot} · {m.name} · {m.sid}")
            if places:
                if places[0]<m.slot: raise Halt("当前识别与已经核对的位置冲突。")
                self.d.swipe(slot_centre(places[0]),slot_centre(m.slot),1200)
                time.sleep(.65)
            else:
                self.tap(slot_centre(m.slot))
                self._search(m,True)
                self.return_work()
            self._verify_member(m)
            im=None

    def _open_bond_equip_destination(self,m):
        self._verify_member(m)
        self.tap((slot_centre(m.slot)[0],477))
        im,state=self.expect("grand","list")
        extra=self.targets[m][1]
        if state!="grand" and extra is not None:
            raise Halt(f"位置 {m.slot} 的 CSV 要求冠位礼装「{extra.name}」，但只打开了普通礼装列表。未选礼装，未交棒 BBC。")
        if state=="grand":
            self._fixed_reference=cut(im,GRAND_BOXES["fixed"])[8:-8,12:-12].copy()
            self._protect(im)
        return im,state

    def _protect(self,im):
        validate_grand(GRAND_POINTS)
        if not is_grand(im) or match(im,self._fixed_reference,GRAND_BOXES["fixed"])[0]<.92:
            raise Halt("固定羁绊槽标记不符，禁止操作冠位弹窗。")

    def _grand_box(self,role):
        if role not in ("normal","extra"): raise Halt("禁止访问固定槽。")
        return GRAND_BOXES[role]

    def _wears(self,im,e,box):
        if not e:
            if "empty" in self.v.marks: return match(im,self.v.marks["empty"][2],box)[0]>=.92
            x,y,w,h=box
            sample=cut(im,(x+14,y+7,w-28,68))
            return self.maa.is_empty(sample)
        if match(im,self.cat.equip_img(e,False),box)[0]<.83: return False
        x,y,w,h=box
        card=box if h==85 else (x,435,w,85)
        return not e.mlb or equip_star(im,card) or (self.v.mlb_team is not None and match(im,self.v.mlb_team,box)[0]>=.90)

    def _pick_equip(self,e):
        if e: self._search(e,False)
        else:
            im,_=self.expect("list")
            if self.v.marked(im,"remove"):
                pos=centre(self.v.marks["remove"][0])
            else:
                self.normalize_zoom(False)
                im,_=self.expect("list")
                pos=next((pt for img in self.maa.template("卸下当前礼装")
                          if (pt:=self.v.locate(im,img,(70,355,1150,355),.9))),None)
            if not pos: raise Halt("未能确认卸下按钮。")
            if list_type(im)=="servant": raise Halt("当前是队员列表，禁止使用礼装卸下动作。")
            self.tap(pos)
        im,state=self.expect("list","grand",self.work_page())
        if state=="list":
            self.tap(self.v.locate(im,APPLY,(1040,255,190,100),.85) or ((1134,302) if list_type(im)=="equip" else None))
            self.expect("grand",self.work_page(),"confirm")

    def _grand_change(self,m,im,targets,verify,clearing=False):
        # 空白冠位列不要求额外槽。意外进入三槽时，仅允许修改左侧普通礼装。
        self._protect(im)
        active=() if m.manual_normal else (("normal",targets[0]),)
        if m.manual_normal and self._wears(im,None,self._grand_box("normal")):
            raise Halt("手动礼装槽为空，请先装备。")
        keep_role="normal" if m.manual_normal else "extra"
        kept=None
        if targets[1] is not None:
            active+=(("extra",targets[1]),)
        if m.manual_normal or targets[1] is None:
            kept=cut(im,self._grand_box(keep_role))[10:-10,15:-15].copy()
        for role,e in active:
            self._protect(im)
            roi=self._grand_box(role)
            if self._wears(im,e,roi): continue
            if clearing:
                if self._wears(im,None,roi): continue
                e=None
            if verify: raise Halt(f"位置 {m.slot} 的冠位子槽复核未通过。")
            self.log(f"位置 {m.slot} · {'普通' if role=='normal' else '冠位'}槽 · {e.name if e else '卸下'}")
            self.tap(centre(GRAND_POINTS[role]))
            self.expect("list")
            self._pick_equip(e)
            im,state=self.expect("grand",self.work_page(),"confirm")
            if state!="grand":
                self.return_work()
                original=self._fixed_reference
                im,_=self._open_bond_equip_destination(m)
                self._fixed_reference=original
            self._protect(im)
            if not self._wears(im,e,roi): raise Halt(f"位置 {m.slot} 的冠位子槽换装未通过复核。")
        self._protect(im)
        if kept is not None:
            cv,np=vision()
            now=cut(im,self._grand_box(keep_role))[10:-10,15:-15]
            if float(cv.absdiff(now,kept).mean())>8:
                raise Halt(f"位置 {m.slot} 需保留的礼装发生变化，停止确认。")
        if not clearing and not all(self._wears(im,e,self._grand_box(role)) for role,e in active):
            raise Halt(f"位置 {m.slot} 的已指定子槽复核失败。")
        if verify: self.tap((436,562))
        else: self.tap((839,562))
        self.return_work()

    def _equips(self,seg,verify=False,clearing=False):
        for m in seg.members:
            normal,extra=self.targets[m]
            im=self._verify_member(m)
            box=equip_box(m.slot)
            if m.manual_normal and not extra:
                if self._wears(im,None,box): raise Halt(f"位置 {m.slot} 手动礼装槽为空。")
                continue
            if not extra and self._wears(im,normal,box): continue
            if not extra and clearing:
                if self._wears(im,None,box): continue
                normal=None
            if verify and not extra: raise Halt(f"位置 {m.slot} 的普通礼装复核失败。")
            im,state=self._open_bond_equip_destination(m)
            if state=="grand":
                self._grand_change(m,im,(normal,extra),verify,clearing)
            else:
                self._pick_equip(normal)
                self.return_work()
                self.wait(lambda p:self.page(p)==self.work_page() and self._wears(p,normal,box),
                          f"位置 {m.slot} 的礼装及满破状态",5)

    def _tea_state(self,im):
        def seen(name,roi): return bool(self.v.locate(im,TEA+name+".png",roi,.90))
        if seen("popup_frame",(160,75,100,100)) and seen("popup_teapot_icon",(680,365,80,70)):
            kind,prefix,box="popup","",(775,365,80,85)
        elif self.page(im)=="confirm" and seen("bar_teapot_icon",(750,640,95,80)):
            kind,prefix,box="bar","bar_",(840,640,95,80)
        else: return None
        on,off=[seen(prefix+"toggle_"+k,box) for k in ("on","off")]
        if on==off: return None
        return kind,on

    def _tea(self,want):
        _,(where,enabled)=self.wait(self._tea_state,"茶壶图标和开关")
        if enabled!=want:
            self.tap((884,678) if where=="bar" else (814,404))
            _,(where,enabled)=self.wait(self._tea_state,"切换后的茶壶")
            if where=="popup" and enabled!=want:
                self.tap((814,404))
                _,(where,enabled)=self.wait(self._tea_state,"茶壶弹窗开关")
        if enabled!=want: raise Halt("茶壶状态与 CSV 不符。")
        if where=="popup":
            self.tap((640,564))
            self.expect("confirm")

    def change(self,seg):
        self.support_slot=seg.support_slot
        self.log(f"第 {self.support_slot} 位 · {seg.support_kind}。自有冠位礼装位置 · {list(seg.grand_slots) or '无'}。")
        self.expect("support")
        _,point=self.wait(lambda im:support_target(im,self.v),"首行助战头像",timeout=10)
        self.tap(point)
        im,_=self.expect("confirm",timeout=18)
        self.verify_support(im)
        self.return_work()
        self._servants(seg)
        # 先释放错位礼装，避免“同队已装备”导致选错或 COST 卡死。
        self._equips(seg,clearing=True)
        self._equips(seg)
        self._equips(seg,True)
        if not self.c["direct_edit"]:
            im,_=self.expect("edit")
            self.tap(self.v.locate(im,EDIT,(1050,610,230,110),.84))
            im,state=self.expect("second","confirm")
            if state=="second": self.tap(self.v.locate(im,SECOND,(724,583,232,101),.88))
        self.expect("confirm")
        self._tea(seg.tea)
        im,_=self.expect("confirm")
        self.verify_support(im)
        for m in seg.members:
            if not self._matches(im,m,m.slot): raise Halt(f"保存后从者 {m.sid} 复核失败。")
            normal,extra=self.targets[m]
            if m.manual_normal and not extra:
                if self._wears(im,None,equip_box(m.slot)): raise Halt(f"位置 {m.slot} 手动礼装槽为空。")
                continue
            if not extra and not self._wears(im,normal,equip_box(m.slot)):
                raise Halt(f"保存后位置 {m.slot} 普通礼装复核失败。")
        self.tap(slot_centre(self.support_slot))
        self.expect("support",timeout=16)
        self.log("已返回助战页，交给 BBC 选择正式助战。")
