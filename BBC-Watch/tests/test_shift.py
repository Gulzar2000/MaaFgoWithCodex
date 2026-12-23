import csv,io,json,os,socket,struct,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import config_store as store
from csv_schedule import parse_bytes,read_schedule,FIELDS,equip_info
from items import candidates
from battle_session import request,parse_report,Report,check_team
from scheduler import Engine,initial,audit,fingerprint,rehearse
from adb_viewport import Viewport,infer_viewport,vision
from formation_changer import FormationChanger,Halt,InventoryFull,ZOOM
from profile_cn import GRAND_POINTS
from team_files import describe
from vision import validate_grand,centre,BattleObserver
DEMO=store.asset("samples/demo.csv")
CFG=store.defaults()

def change(row,col,value):
    a=list(csv.reader(io.StringIO(DEMO.decode("utf-8-sig"))))
    a[row][FIELDS.index(col)]=value
    s=io.StringIO()
    csv.writer(s).writerows(a)
    return s.getvalue().encode("utf-8")

class ScheduleTests(unittest.TestCase):
    def test_parse(self):
        s=parse_bytes(DEMO)
        self.assertEqual([3,2,1],[g.count for g in s.segments])
        a,b=s.segments[0].members[:2]
        self.assertEqual(a.name,b.name)
        self.assertNotEqual(a.sid,b.sid)
        self.assertEqual([2,3,4,5,6],[m.slot for m in s.segments[0].members])

    def test_alias_and_mlb(self):
        self.assertEqual(equip_info("英灵肖像 · 满破"),("英灵肖像",True))
        self.assertEqual(equip_info(""),("",False))
        self.assertEqual(parse_bytes(change(1,"从者ID","00020")).segments[0].members[0].sid,"00020")

    def test_gb(self):
        self.assertEqual(parse_bytes(DEMO.decode('utf-8-sig').encode("gb18030")).encoding,"gb18030")

    def test_refuse_bad_rows(self):
        for mutant in [change(1,"从者ID",""),change(1,"位置","3"),change(6,"起始局","5"),change(6,"起始局","2"),
                       change(2,"茶壶","关"),change(7,"编队","其他"),change(1,"从者ID","990300"),
                       change(1,"从者ID","1.0"),change(1,"茶壶","错误值"),change(0,"战斗形象","错误表头")]:
            with self.assertRaises(ValueError):parse_bytes(mutant)

    def test_dream(self):
        self.assertEqual(candidates(parse_bytes(DEMO).segments[0])[0][0][-1],10)
        self.assertEqual(candidates(parse_bytes(DEMO).segments[-1]),([],[]))
        x=parse_bytes(change(2,'本段达标','')).segments[0]
        self.assertEqual(candidates(x)[0][0][-1],10)
        self.assertEqual(candidates(parse_bytes(change(2,'本段到达等级','Lv.9')).segments[0]),([],[]))

    def test_tea(self):
        data=DEMO.decode("utf-8-sig").replace(",开,",",使用,").replace(",关,",",,")
        self.assertEqual([g.tea for g in parse_bytes(data.encode()).segments],[True,False,False])

    def test_rehearse(self):
        a=rehearse(CFG,parse_bytes(DEMO))
        self.assertEqual(a[0]['requests'],[3,2])
        self.assertEqual(sum(sum(o["success"]) for o in a),6)

    def test_cfg(self):
        with self.assertRaises(ValueError): store.validate({"entry":[float("nan"),.2]})
        with self.assertRaises(ValueError): store.validate({"stars":[5]})
        with self.assertRaises(ValueError): store.validate({"port":0})
        self.assertEqual(CFG["ai_provider"],"codex")
        self.assertEqual(store.validate({"ai_provider":"agy"})["ai_provider"],"agy")
        with self.assertRaises(ValueError): store.validate({"ai_provider":"unknown"})
        c=store.validate({"port":26777,"teams":{"a":"a.json"},"segments":{"1-2":"b.json"}})
        self.assertEqual(store.binding(c,SimpleNamespace(key="1-2",team="a")),"b.json")

class Signals(unittest.TestCase):
    def test_tcp_fragments(self):
        with socket.socket() as srv:
            srv.bind(("127.0.0.1",0))
            srv.listen()
            def answer():
                with srv.accept()[0] as s:
                    f=s.makefile('rb')
                    size=struct.unpack(">I",f.read(4))[0]
                    obj=json.loads(f.read(size))
                    self.result=obj
                    out=json.dumps(dict(success=True,times=3)).encode()
                    for b in struct.pack(">I",len(out))+out: s.sendall(bytes([b]))
            t=threading.Thread(target=answer,daemon=True)
            t.start()
            self.assertEqual(request(*srv.getsockname(),"set_run_times",{"times":3})["times"],3)
            t.join(3)
            self.assertEqual(self.result,{"cmd":"set_run_times","args":{"times":3}})

    def test_normal(self):
        p=dict(title="脚本停止！",type="showwarning",message="页面0任务结束！\n已完成设定次数脚本任务！")
        self.assertTrue(parse_report([p],8).complete)
        self.assertTrue(parse_report([{**p,"message":"页面0任务结束！\n已完成设定次数刷本任务！"}],1).complete)
        self.assertIsNone(parse_report([p],8,5).count)
        self.assertIsNone(parse_report([{**p,"message":"任务停止"}],8).count)
        self.assertIsNone(parse_report([{**p,"message":"疑似游戏已闪退"}],8).count)
        self.assertIsNone(parse_report([],8).count)

    def test_full(self):
        full=dict(title="脚本停止!",message="从者持有数达上限")
        self.assertTrue(parse_report([full],12).full)
        self.assertIsNone(parse_report([full],12).count)
        self.assertIsNone(parse_report([full],12,7).count)
        explicit={**full,"message":"从者持有数达上限\n本次完成7局"}
        self.assertEqual(parse_report([explicit],12,7).count,7)
        self.assertIsNone(parse_report([explicit],12,6).count)
        self.assertFalse(parse_report([full],12,7).complete)

    def test_observe(self):
        d,v=Mock(),Mock()
        v.marks={"battle":1,"result":2}
        d.shot.side_effect=list("rrbbbrrrrbbrr")
        v.marked.side_effect=lambda im,kind: im==kind[0]
        o=BattleObserver(d,v,lambda _:None)
        for _ in range(13):o.observe()
        self.assertEqual(o.count,2)

    def test_bbc_placeholder(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'t.json'
            obj={'servant_0_name':'甲','servant_1_name':'乙','servant_2_name':'岸波白野(男性)','assistIdx':0}
            store.write_json(file,obj)
            seg=parse_bytes(DEMO).segments[0]
            info=describe({**CFG,"teams":{seg.team:str(file)}},seg)
            self.assertTrue("占位" in info["warnings"][0])
            self.assertEqual(store.read_json(file),obj)
            store.write_json(file,{"team":{"onFieldSvts":[]}})
            with self.assertRaises(ValueError): check_team(file)

class Geometry(unittest.TestCase):
    def test_coords(self):
        q=Viewport(133,22,1440,810)
        for xy in [(133,22),(1572,831),(777,320)]:self.assertEqual(q.pixel(q.ratio(*xy)),xy)
        with self.assertRaises(ValueError): q.pixel((1.2,0))

    def test_grand(self):
        validate_grand(GRAND_POINTS)
        self.assertEqual([centre(GRAND_POINTS[k]) for k in ["normal","fixed","extra"]],[(390,310),(640,310),(890,310)])
        with self.assertRaises(ValueError):validate_grand({**GRAND_POINTS,"fixed":GRAND_POINTS["normal"]})
        with self.assertRaises(Halt):FormationChanger.__new__(FormationChanger)._grand_box("fixed")

    def test_viewports(self):
        try:cv,np=vision()
        except RuntimeError:self.skipTest("需要 cv2")
        a=np.random.default_rng(7).integers(15,246,(360,640,3),dtype=np.uint8)
        for borders,color in [((0,0,30,50),(0,0,0)),((15,25,0,0),(205,115,34)),((10,12,40,29),(12,7,10))]:
            pic=cv.copyMakeBorder(a,*borders,cv.BORDER_CONSTANT,value=color)
            r=infer_viewport(pic)
            self.assertEqual(r,Viewport(borders[2],borders[0],640,360))
            self.assertEqual(r.crop(pic).shape,(720,1280,3))
        with self.assertRaises(ValueError):infer_viewport(np.zeros_like(a))

    @patch("formation_changer.time.sleep",lambda n:None)
    def test_automatic_zoom(self):
        f=FormationChanger.__new__(FormationChanger)
        f.maa=Mock()
        f.maa.template.return_value=[ZOOM[0]]
        f.maa.point.return_value=(24,674)
        f.tap=Mock()
        with patch('formation_changer.list_type',return_value="servant"):
            f.wait=Mock(side_effect=[(None,z) for z in ZOOM[::-1]])
            f.normalize_zoom(True)
            self.assertEqual(f.tap.call_count,2)
            f.wait=Mock(side_effect=[(None,ZOOM[0])])
            f.normalize_zoom(True)
            self.assertEqual(f.tap.call_count,2)
            f.wait=Mock(side_effect=[(None,ZOOM[-1])]*3)
            with self.assertRaises(Halt):f.normalize_zoom(True)
            self.assertEqual(f.tap.call_count,3)

class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.folder=Path(self.tmp.name)
        self.s=parse_bytes(DEMO,self.folder/"test.csv")
        self.path=self.folder/"test.json"
        store.write_json(self.path,{"servant_0_name":"甲","servant_1_name":"乙","servant_2_name":"丙","assistIdx":0})
        self.c={**CFG,"teams":{seg.team:str(self.path) for seg in self.s.segments}}
        self.e=Engine(self.c,self.s,lambda s:None,path=self.folder/"progress.json")
        self.e.p=initial(self.c,self.s,fingerprint(self.c,self.s))
        self.e.form=Mock()
        self.e.bbc=Mock(owned=False)
        self.e.v=SimpleNamespace(marks={})
        self.e.d=Mock()
        self.calls=[]
        self.results=[]
        def run(n,observer,cancel,started):
            self.calls.append(n)
            started()
            value=self.results.pop(0)
            if isinstance(value,Exception):raise value
            return value
        self.e.bbc.run.side_effect=run

    def tearDown(self):self.tmp.cleanup()

    def test_missing_result_never_resumes(self):
        self.c.update(ember="store",return_steps=2)
        self.results=[parse_report([],3,1,True)]
        with patch("ember_handler.process") as process:
            self.e.execute()
            process.assert_not_called()
        self.assertEqual(self.calls,[3])
        self.assertEqual(self.e.p["phase"],"audit")
        self.assertEqual(self.e.p["completed"],0)

    def test_ai_return_to_map(self):
        self.c.update(ai_recover=True,ai_quest="A")
        self.e.form.enter.side_effect=[Halt("offline"),None,None]
        self.results=[Report(1,False,"early"),Report(2,False,"ok",True)]
        with patch("schedule_recovery.return_to_map") as restore:
            self.e.execute()
            self.assertEqual(restore.call_count,2)
        self.assertEqual(self.calls,[3,2])
        self.assertEqual(self.e.p["index"],1)

    def test_ai_unknown_result_still_audited(self):
        self.c.update(ai_recover=True,ai_quest="A")
        self.results=[Report(None,False,"unknown")]
        with patch("schedule_recovery.return_to_map") as restore:
            self.e.execute()
            restore.assert_not_called()
        self.assertEqual(self.e.p["phase"],"audit")

    def test_same_coordinates_new_quest(self):
        with patch("vision.key_dir",return_value=self.folder):
            mark=self.folder/"entry.json"
            store.write_json(mark,dict(xy=[.5,.5],image="A"))
            before=fingerprint(self.c,self.s)
            store.write_json(mark,dict(xy=[.5,.5],image="B"))
            self.assertNotEqual(before,fingerprint(self.c,self.s))

    def test_resume_by_route(self):
        self.c.update(ember="store",return_steps=2)
        self.results=[Report(1,True,""),Report(2,False,"",True)]
        with patch("ember_handler.process") as process, patch("ember_handler.back") as back:
            self.e.execute()
            process.assert_called_once()
            back.assert_called_once()
        self.assertEqual(self.calls,[3,2])
        self.assertEqual(self.e.form.change.call_count,1)
        self.assertEqual(self.e.p["index"],1)
    def test_repeated_full(self):
        self.c.update(ember="store",return_steps=2)
        self.e.form.enter.side_effect=InventoryFull
        with patch("ember_handler.process") as process, patch("ember_handler.back"):
            self.e.execute()
            process.assert_called_once()
        self.assertEqual(self.e.p["phase"],"full")
        self.assertFalse(self.calls)
    def test_mid_full(self):
        self.results=[Report(1,True,""),Report(2,False,"",True)]
        self.e.execute()
        self.assertEqual(self.e.p["phase"],"full")
        self.assertEqual(self.e.p["completed"],1)
        self.e.save("map")
        self.e.execute()
        self.assertEqual(self.calls,[3,2])
        self.assertEqual(self.e.form.change.call_count,1)
        self.assertEqual(self.e.p["index"],1)

    def test_before_full(self):
        self.e.form.enter.side_effect=InventoryFull
        self.e.execute()
        self.assertEqual(self.e.p["phase"],"full")
        self.assertFalse(self.e.p["changed"])
        self.assertFalse(self.calls)

    def test_no_guess(self):
        self.results=[OSError("断线")]
        with self.assertRaises(OSError): self.e.execute()
        self.assertEqual(self.e.p["phase"],"audit")
        for val in (-1,4,False):
            with self.assertRaises(Halt): audit(self.e.p,self.s.segments[0],val)
        audit(self.e.p,self.s.segments[0],2)
        self.results=[Report(1,False,"",True)]
        self.e.execute()
        self.assertEqual(self.calls,[3,1])
        self.assertEqual(self.e.form.change.call_count,1)

    def test_complete(self):
        self.results=[Report(n,False,"",True) for n in [3,2,1]]
        self.e.execute(False)
        self.assertEqual(self.e.p["phase"],"done")
        self.assertEqual(self.calls,[3,2,1])

    def test_dream(self):
        self.c["dreamfire"]=True
        self.results=[Report(3,False,"",True)]
        self.e.execute()
        self.assertEqual(self.e.p["phase"],"dream")
        self.assertEqual(self.e.p["index"],0)
        self.assertEqual(self.e.p["completed"],3)

    def test_team_change(self):
        store.write_json(self.path,{"servant_0_name":"甲","servant_1_name":"乙","servant_2_name":"丁","assistIdx":0})
        with self.assertRaises(Halt):self.e.execute()
        self.assertFalse(self.calls)


# 只构造小型图像函数，重放 NumPy 内部导入路径。用户机器上还会再调用安装目录里的真实函数。
MATCHER_FIXTURE="""
SERVANT_LIST_FACE_X=(97,284,472,659,847,1035)
SERVANT_LIST_FALLBACK_Y=(206,406)
SERVANT_LIST_FACE_SIZE=158
SERVANT_LIST_FEATURE_REGION=(44,44,114,57)
SERVANT_LIST_FEATURE_SIZE=(48,38)
SERVANT_LIST_FEATURE_THRESHOLD=0.88
SERVANT_LIST_FEATURE_MARGIN=0.03
EMPTY_EQUIP_STD_MAX=12
EMPTY_EQUIP_SATURATED_RATIO_MAX=0.04
def _normalized_servant_list_feature(im):
    v=cv2.resize(im[44:101,44:158],(48,38)).astype(np.float32).reshape(-1)
    v-=v.mean()
    length=float(np.linalg.norm(v))
    return v/length if length>0 else None
def _servant_list_footer_origins(mask):
    return np.flatnonzero(np.diff(np.r_[0,mask,0])>0)
def _visible_servant_list_features(im):
    mask=cv2.inRange(cv2.cvtColor(im,cv2.COLOR_BGR2HSV),(0,150,180),(179,255,255))
    origins=_servant_list_footer_origins(mask.any(axis=1))
    out=[]
    for y in SERVANT_LIST_FALLBACK_Y:
        for x in SERVANT_LIST_FACE_X:
            v=_normalized_servant_list_feature(im[y:y+158,x:x+158])
            if v is not None:
                out.append(((x+79,y+79),v))
    return out
def _match_servant_list_cards(im,cards):
    items=_visible_servant_list_features(im)
    if not items: return None
    key,card=cards[0]
    scores=np.stack([v for _,v in items])@_normalized_servant_list_feature(card)
    i=int(scores.argmax())
    return float(scores[i]),items[i][0],key,1.
"""

def make_test_root(root):
    path=root/"agent/custom/formation_action.py"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(MATCHER_FIXTURE,encoding="utf-8")
    nodes={key:{"recognition":{"param":{"template":ZOOM[0]}}}
           for key in ("自动编队-图标大小检测","自动编队-礼装图标大小检测","自动编队-礼装筛重置",
                       "自动编队-礼装筛点满破","自动编队-礼装筛点决定","自动编队-卸下当前礼装")}
    store.write_json(root/"resource/base/pipeline/自动编队.json",nodes)
    return {**CFG,"root":str(root),"resource":""}

def ordinary_or_grand(friend=False,own=False,omit=False,mash=False):
    title=[n for n in FIELDS if not (omit and n=="冠位礼装")]
    out=io.StringIO()
    w=csv.DictWriter(out,title,extrasaction="ignore")
    w.writeheader()
    for pos in range(1,7):
        m=mash and pos==6
        w.writerow({"起始局":1,"结束局":1,"位置":pos,"编队":"混合验证","茶壶":"关",
                    "从者":"助战" if pos==1 else "玛修" if m else "队员"+str(pos),
                    "从者ID":"" if pos==1 else 800100 if m else 300000+pos,
                    "普通礼装":"午餐" if pos==1 else "",
                    "冠位礼装":"午茶" if pos==1 and friend else "礼装乙" if own and pos==4 else ""})
    return parse_bytes(out.getvalue().encode("utf-8"))

def bbc_obj(grand=False):
    return {"servant_0_name":"好友","servant_1_name":"队员2","servant_2_name":"岸波白野",
            "assistIdx":0,"assistMode":"冠位助战" if grand else "普通助战",
            "assistEquip":[["午餐"],None,["午茶"]] if grand else [["午餐"],None,None]}

class LocalMatcher(unittest.TestCase):
    def setUp(self):
        try: self.cv,self.np=vision()
        except RuntimeError: self.skipTest("需要本地 OpenCV")

    def test_numpy_and_nonempty_card(self):
        from formation_matcher import Maa,load_matcher,_numpy_internal_import
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            m=Maa(make_test_root(root))
            self.assertEqual(m.self_test(),(176,285))
            with self.assertRaises(ImportError): _numpy_internal_import("os")
            file=root/"agent/custom/formation_action.py"
            file.write_text(MATCHER_FIXTURE.replace("v-=v.mean()","import os\n    v-=v.mean()"),encoding="utf-8")
            with self.assertRaises(ValueError): load_matcher(file)

    def test_check_no_mash_or_crown_condition(self):
        import local_check
        from formation_changer import GRAND
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            c=make_test_root(root)
            s=ordinary_or_grand(omit=True,mash=True)
            v=Mock(marks={})
            v.find.side_effect=lambda path,*a:None if path==GRAND else True
            cat=Mock()
            cat.servant.side_effect=lambda member:{"name":member.name}
            with patch.object(local_check,"Vision",return_value=v),patch.object(local_check,"Catalog",return_value=cat),patch.object(local_check,"DATA",root):
                actual=local_check.inspect_install(c,s)
                self.assertIn("0 项",actual)
                text=(root/"本机检查.txt").read_text(encoding="utf-8-sig")
                self.assertIn("空白画面和非空测试头像均已通过",text)
                self.assertIn("普通助战 1 段",text)
                self.assertNotIn("玛修",text)
                self.assertNotIn("圣骑士",text)
                self.assertFalse(any(call.args[0]==GRAND for call in v.find.call_args_list))

    def test_extra_not_requested_never_taps_other_slots(self):
        from profile_cn import GRAND_BOXES
        im=self.np.zeros((720,1280,3),dtype=self.np.uint8)
        f=FormationChanger.__new__(FormationChanger)
        f._protect=Mock()
        f.log=Mock()
        f.tap=Mock()
        f._wears=Mock(side_effect=[False,True,True])
        f._pick_equip=Mock()
        f.return_work=Mock()
        f.expect=Mock(side_effect=[(im,"list"),(im,"grand")])
        f.c={"direct_edit":True}
        member=ordinary_or_grand().segments[0].members[2]
        f._grand_change(member,im,(None,None),False)
        self.assertEqual([x.args[0] for x in f.tap.call_args_list],[(390,310),(839,562)])
        self.assertTrue(all(x.args[2]==GRAND_BOXES["normal"] for x in f._wears.call_args_list))
        f._pick_equip.assert_called_once_with(None)

    def test_manual_normal_only_taps_extra(self):
        from dataclasses import replace
        m=replace(ordinary_or_grand(own=True).segments[0].members[2],normal="其它五星")
        im=self.np.zeros((720,1280,3),dtype=self.np.uint8)
        f=FormationChanger.__new__(FormationChanger)
        f.tap,f.log,f._protect,f.return_work,f._pick_equip=[Mock() for _ in range(5)]
        f._wears=Mock(side_effect=[False,False,True,True])
        f.expect=Mock(side_effect=[(im,"list"),(im,"grand")])
        f.c={"direct_edit":True}
        extra=SimpleNamespace(name=m.grand)
        f._grand_change(m,im,(None,extra),False)
        self.assertEqual([x.args[0] for x in f.tap.call_args_list],[(890,310),(839,562)])
        f._pick_equip.assert_called_once_with(extra)
        f._wears=Mock(return_value=True)
        f.tap.reset_mock()
        with self.assertRaises(Halt): f._grand_change(m,im,(None,extra),False,True)
        f.tap.assert_not_called()

    def test_other_crowned_member_both_slots(self):
        im=self.np.zeros((720,1280,3),dtype=self.np.uint8)
        f=FormationChanger.__new__(FormationChanger)
        f._protect=Mock()
        f.log=Mock()
        f.tap=Mock()
        f._wears=Mock(side_effect=[False,True,False,True,True,True])
        f._pick_equip=Mock()
        f.return_work=Mock()
        f.expect=Mock(side_effect=[(im,"list"),(im,"grand")]*2)
        f.c={"direct_edit":True}
        member=ordinary_or_grand(own=True).segments[0].members[2]
        extra=SimpleNamespace(name=member.grand)
        f._grand_change(member,im,(None,extra),False)
        self.assertEqual([x.args[0] for x in f.tap.call_args_list],[(390,310),(890,310),(839,562)])
        self.assertEqual([x.args[0] for x in f._pick_equip.call_args_list],[None,extra])

class SupportTypes(unittest.TestCase):
    def test_loot_only_taps_next_and_close(self):
        f=FormationChanger.__new__(FormationChanger)
        f.v=Mock(marks={"loot":True})
        f.v.marked.return_value=True
        f.v.locate.side_effect=[(1100,636),(1100,636),(440,550)]
        f.frame=Mock(return_value="loot")
        f.page=Mock(return_value="")
        f.tap=Mock()
        f.expect=Mock(side_effect=[("prompt","repeat"),("map","map")])
        with patch("formation_changer.time.sleep"):
            f.leave()
        self.assertEqual([c.args[0] for c in f.tap.call_args_list],[(1100,636),(440,550)])

    def test_transition_resets_two_frame_check(self):
        from adb_viewport import BlankFrame
        f=FormationChanger.__new__(FormationChanger)
        f.frame=Mock(side_effect=["A",BlankFrame(),"A","A"])
        with patch("formation_changer.time.sleep"):
            self.assertEqual(f.wait(lambda im:im,"test"),("A","A"))
        self.assertEqual(f.frame.call_count,4)
        f.frame=Mock(side_effect=ValueError("wrong viewport"))
        with self.assertRaises(ValueError): f.wait(lambda im:im,"test")

    def test_duel_rejects_different_title_and_cost(self):
        from vision import Vision,duel_signature
        _,np=vision()
        im=np.zeros((720,1280,3),dtype=np.uint8)
        v=Vision.__new__(Vision)
        v.marks={"duel":([.65,.78],None,duel_signature(im))}
        im[310:330,685:735]=255
        self.assertTrue(v.marked(im,"duel"))
        for x,y in [(803,115),(745,270),(810,556)]:
            changed=im.copy()
            changed[y:y+10,x:x+5]=255
            self.assertFalse(v.marked(changed,"duel"))

    def test_portrait_not_grand_details(self):
        from formation_changer import support_target
        view=Mock()
        view.locate.return_value=(1134,235)
        with patch("formation_changer.support_page",return_value=True), patch("formation_changer.first_support_button",return_value=(1134,235)) as first:
            self.assertEqual(support_target(None,view),(127,277))
            view.locate.return_value=(1134,300)
            self.assertIsNone(support_target(None,view))
            first.return_value=None
            view.locate.return_value=(1134,435)
            self.assertIsNone(support_target(None,view))

    def test_independent_four_combinations(self):
        from formation_changer import template_set,GRAND
        from gui.report import summary
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"bbc.json"
            for friend in (False,True):
                for own in (False,True):
                    with self.subTest(friend=friend,own=own):
                        s=ordinary_or_grand(friend,own)
                        seg=s.segments[0]
                        self.assertEqual([4] if own else [],list(seg.grand_slots))
                        self.assertEqual(GRAND in template_set(s.segments),own)
                        self.assertEqual(summary(s)["groups"][0]["support_kind"],"冠位助战" if friend else "普通助战")
                        obj=bbc_obj(friend)
                        c={**CFG,"teams":{seg.team:str(p)}}
                        store.write_json(p,obj)
                        self.assertEqual(describe(c,seg,True)["mode"],seg.support_kind)
                        self.assertEqual(store.read_json(p),obj)
                        store.write_json(p,bbc_obj(not friend))
                        with self.assertRaisesRegex(ValueError,"需要"+seg.support_kind): describe(c,seg,True)

    def test_ordinary_formats_and_ambiguous_options(self):
        seg=ordinary_or_grand(omit=True).segments[0]
        self.assertFalse(seg.grand_slots)
        self.assertEqual(seg.support_kind,"普通助战")
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"bbc.json"
            c={**CFG,"teams":{seg.team:str(p)}}
            for value in ("午餐",["午餐"],[["午餐"]],["午餐",None,None],[["午餐"],[],[]]):
                store.write_json(p,{**bbc_obj(),"assistEquip":value})
                self.assertEqual(describe(c,seg)["mode"],"普通助战")
            for value in (["午餐","午茶"],["错误"],[["午餐"],None,["午茶"]],None):
                store.write_json(p,{**bbc_obj(),"assistEquip":value})
                with self.assertRaises(ValueError): describe(c,seg)
            store.write_json(p,{**bbc_obj(),"assistMode":"未知"})
            with self.assertRaisesRegex(ValueError,"无法核实"): describe(c,seg)

    def test_wrong_screen_stops(self):
        f=FormationChanger.__new__(FormationChanger)
        f._verify_member=Mock()
        f.tap=Mock()
        f.expect=Mock(return_value=(None,"list"))
        m=ordinary_or_grand(own=True).segments[0].members[2]
        f.targets={m:(None,SimpleNamespace(name="礼装乙"))}
        with self.assertRaisesRegex(Halt,"位置 4"): f._open_bond_equip_destination(m)
        self.assertEqual(f.tap.call_count,1)
        other=ordinary_or_grand(own=False).segments[0].members[2]
        f.targets={other:(None,None)}
        self.assertEqual(f._open_bond_equip_destination(other)[1],"list")

    def test_normal_gear_remove_on_plain_list(self):
        seg=ordinary_or_grand().segments[0]
        m=seg.members[0]
        f=FormationChanger.__new__(FormationChanger)
        f.c={"direct_edit":True}
        f.targets={m:(None,None)}
        f._verify_member=Mock()
        f._wears=Mock(return_value=False)
        f._open_bond_equip_destination=Mock(return_value=(None,"list"))
        f._pick_equip=Mock()
        f._grand_change=Mock()
        f.wait=Mock()
        f.return_work=Mock()
        f._equips(SimpleNamespace(members=[m]))
        f._pick_equip.assert_called_once_with(None)
        f._grand_change.assert_not_called()
        f.wait.assert_called_once()

    def test_ordinary_chaldea_no_stale_crown(self):
        from team_files import chaldea_group
        seg=ordinary_or_grand().segments[0]
        cat=Mock()
        cat.equip.side_effect=lambda a:SimpleNamespace(eid=12,mlb=False) if a=="午餐" else None
        friend=dict(supportType="friend",equip1=dict(id=12))
        old=dict(svtId=int(seg.members[0].sid),grandSvt=True,equip2=dict(id=97),equip3=dict(id=98))
        base=dict(team=dict(onFieldSvts=[friend,old,None],backupSvts=[None,None,None]))
        new=chaldea_group(seg,base,cat)["team"]["onFieldSvts"][1]
        self.assertFalse(new["grandSvt"])
        self.assertNotIn("equip2",new)
        self.assertNotIn("equip3",new)
        self.assertEqual(old["equip2"]["id"],97)
        friend["grandSvt"]=True
        with self.assertRaisesRegex(ValueError,"普通助战"): chaldea_group(seg,base,cat)

class Changes(unittest.TestCase):
    def test_third(self):
        from team_files import sync
        from team_files import runtime_team
        seg=parse_bytes(DEMO).segments[0]
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            file=folder/'t.json'
            page=dict(server='CH',assistIdx=0,servant_0_name='好友',servant_1_name='主力',servant_2_name='岸波白野(男性)',round1_turns=1,round1_turn0_skill=[1,[6,1]],round1_turn0_np=[1])
            store.write_json(file,page)
            c={**CFG,'teams':{seg.team:str(file)},'bbc_dir':td}
            people={'主力':{'SN':'990200'},'目标':{'SN':990300}}
            table=folder/'servant_info_CH.json'
            store.write_json(table,people)
            with patch('team_files.DATA',folder):
                self.assertEqual(store.read_json(runtime_team(c,seg)),dict(page,servant_2_name='目标'))
                self.assertEqual(runtime_team(dict(c,third='fixed'),seg),file)
            self.assertEqual(store.read_json(file),page)
            with self.assertRaises(ValueError):sync(c,dict(page,round1_turn0_np=[3]),seg)
            with self.assertRaises(ValueError):sync(c,dict(page,round1_turn0_skill=[[4,3]]),seg)
            store.write_json(table,dict(people,重名={'SN':990300}))
            with self.assertRaises(ValueError):sync(c,page,seg)

    def test_two_marks(self):
        from ember_handler import samples,overflow
        try:import numpy as np
        except ImportError:self.skipTest('需要 OpenCV 与 NumPy')
        im=np.zeros((720,1280,3),np.uint8)
        self.assertFalse(overflow(im))
        for i,(x,y,t) in enumerate(samples()):
            h,w=t.shape[:2]
            im[y:y+h,x:x+w]=t
            self.assertEqual(overflow(im),bool(i))

    def trial(self,capacity,sale=True,found=True):
        from ember_worker import clean
        values=iter(capacity)
        self.events=[]
        events=self.events
        class Base:
            def __init__(self,ctx,config):
                self.sold=self.stored=0
                if config['sell_servants'] or config['sell_wz'] or config['sell5']: raise AssertionError()
            def storage_capacity(self):return next(values)
            def require_selection(self,n,key):events.append(n)
            def sell_experience_card(self):events.append('sell');self.sold+=1
            def cleanup_experience_once(self,store):
                if store:
                    self.storage_capacity()
                    if not found:return False
                    self.stored+=1
                    events.append('store')
                else:self.sell_experience_card()
                return True
            def return_main(self):events.append('home')
        with patch('ember_worker.time.sleep'):clean(Base,None,sale)
    def test_no_fallback(self):
        for capacity,allow,found in [([0,1],True,True),([None,None],True,True),([0,0],False,True),([1,1],True,False),([False,False],True,True)]:
            with self.assertRaises(RuntimeError):self.trial(capacity,allow,found)
            self.assertFalse(self.events)
    def test_storage_first(self):
        self.trial([1,1])
        self.assertEqual(self.events,['store','home'])
        self.trial([0,0])
        self.assertEqual(self.events,[1,'sell','home'])

class SoloTests(unittest.TestCase):
    def test_slot_combinations(self):
        from bbc_shared.bbc_profile import solo_page
        people={str(i):[str(i)] for i in range(1,4)}
        for assist in range(1,4):
            for main in range(1,4):
                mode='support' if assist==main else str(main)
                page=dict(server='CH',assistIdx=assist-1,round1_turns=1,
                          round1_turn0_skill=[main*3,[11,main]],round1_turn0_np=[main])
                ids=['1','2','3']
                ids[assist-1]=''
                for i in range(1,4):
                    page[f'servant_{i-1}_name']='助战' if i==assist else str(i) if i==main else '占位'
                result=solo_page(page,people,ids,mode)
                for i in range(1,4):
                    self.assertEqual(result[f'servant_{i-1}_name'],'助战' if i==assist else str(i))
                self.assertIn('占位',page.values())
    def test_modes(self):
        from team_files import runtime_team
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            s=parse_bytes(DEMO)
            seg=s.segments[0]
            src=d/'team.json'
            page=dict(server='CH',assistIdx=0,servant_0_name='好友',servant_1_name='甲',servant_2_name='乙',
                      round1_turns=1,round1_turn0_skill=[1,[11,1]],round1_turn0_np=[1])
            store.write_json(src,page)
            store.write_json(d/'servant_info_CH.json',{'二':{'SN':990200},'三':{'SN':990300}})
            cfg=store.validate(dict(third='fixed',bbc_dir=td,teams={g.team:str(src) for g in s.segments},
                                    team_modes={seg.team:'support'}))
            with patch('team_files.DATA',d):
                copy=runtime_team(cfg,seg)
                self.assertEqual(store.read_json(copy),dict(page,servant_1_name='二',servant_2_name='三'))
                self.assertEqual(store.read_json(src),page)
                self.assertNotEqual(fingerprint(cfg,s),fingerprint(dict(cfg,team_modes={}),s))
                self.assertEqual(runtime_team(dict(cfg,team_modes={}),seg),src)
                with self.assertRaises(ValueError):runtime_team(dict(cfg,team_modes={},third='2'),seg)
    def test_owned_carry_equipment(self):
        from team_files import runtime_team
        from bbc_shared.bbc_profile import equipment_page
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            page=dict(bbc_obj(),server="CH",round1_turns=1,round1_turn0_skill=[4,[11,2]],
                      round1_turn0_np=[2],assistTags=["old.png"],assistEquip=[None]*3)
            path=folder/"team.json"
            store.write_json(path,page)
            store.write_json(folder/"servant_info_CH.json",{"队员2":{"SN":300002},"队员3":{"SN":300003}})
            with patch("team_files.DATA",folder):
                for crown in (True,False):
                    seg=ordinary_or_grand(friend=crown).segments[0]
                    seg.support["从者ID"]="123456"
                    c=dict(CFG,teams={seg.team:str(path)},third="2",bbc_dir=td)
                    result=store.read_json(runtime_team(c,seg))
                    self.assertEqual(result["assistMode"],"冠位助战仅礼装" if crown else "仅礼装")
                    self.assertEqual(result["assistEquip"],[["午餐"],None,["午茶"]] if crown else ["午餐",None,None])
                    self.assertEqual(result["assistTags"],[])
                    self.assertEqual(result["round1_turn0_skill"],page["round1_turn0_skill"])
                    self.assertEqual(result["servant_0_name"],"好友")
                    self.assertEqual(result["servant_2_name"],"队员3")
                    self.assertEqual(store.read_json(path),page)
                    with self.assertRaises(ValueError):describe(dict(c,third="fixed"),seg,True)
            with self.assertRaises(ValueError): equipment_page(page)
            with self.assertRaises(ValueError): equipment_page(page,"午餐","午茶 · 满破")
            self.assertEqual(equipment_page(page,"午茶 · 满破")["fullEquip"],1)

    def test_action_guards(self):
        from bbc_shared.bbc_profile import validate_solo
        p=dict(server='CH',assistIdx=0,servant_0_name='好友',servant_1_name='甲',servant_2_name='乙',round1_turns=1)
        for k,v in [('turn0_skill',[4]),('turn0_np',[2]),('turn0_skill',[[11,2]]),
                    ('turn0_skill',[[12,1,4]]),('turn0_strategy',[1]),('turn0_condition',[1])]:
            with self.assertRaises(ValueError): validate_solo({**p,'round1_'+k:v},'support')
        with self.assertRaises(ValueError): validate_solo(p,'1')
        with self.assertRaises(ValueError): store.validate({'team_modes':{'A':'7'}})

class DesktopTests(unittest.TestCase):
    def test_auto_placeholder_gender(self):
        from team_files import enabled
        for name,expected in [('岸波白野(男性)',True),('岸波白野(女性)',False),('岸波白野',False)]:
            for idx in (0,1,2):
                page=dict(assistIdx=idx,servant_2_name=name)
                self.assertEqual(enabled(dict(third='auto'),page),expected and idx!=2)

    def test_no_regrab_for_unchanged_slots(self):
        from formation_changer import FormationChanger
        form=Mock(support_slot=1)
        form.expect.return_value=(object(),None)
        form._matches.side_effect=lambda im,m,pos:m.slot==pos
        FormationChanger._servants(form,parse_bytes(DEMO).segments[0])
        form.expect.assert_called_once()
        form.verify_support.assert_called_once()
        form.tap.assert_not_called()
        self.assertEqual(form._matches.call_count,25)

    def test_adb_local_authorized(self):
        from adb_viewport import connected_devices
        with tempfile.TemporaryDirectory() as td:
            exe=Path(td)/'adb.exe'
            exe.touch()
            with patch('adb_viewport.subprocess.run') as run:
                run.return_value=SimpleNamespace(returncode=0,stdout=b'List of devices attached\n127.0.0.1:1234 device\n127.0.0.1:1235 offline\n10.0.0.1:4444 device\n')
                self.assertEqual(connected_devices(dict(CFG,adb=str(exe)))['devices'],['127.0.0.1:1234'])
                self.assertEqual(run.call_args.args[0],[str(exe),'devices'])

    def test_template_cache(self):
        from vision import Vision
        with tempfile.TemporaryDirectory() as td:
            v=Vision(dict(CFG,resource=td))
            p=v.roots[0]/'a.png'
            p.parent.mkdir(parents=True)
            p.touch()
            v.read=Mock(return_value=object())
            self.assertIs(v.find('a.png'),v.find('a.png'))
            v.read.assert_called_once()

if __name__=='__main__':unittest.main()
