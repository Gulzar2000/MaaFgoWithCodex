import unittest
from unittest.mock import Mock
from PIL import Image
import rotation
from items import tea_mode, milestones, allowances, same_setup, build_segments, set_fire

class ItemTests(unittest.TestCase):
    def test_tea(self):
        self.assertTrue(tea_mode('使用'))
        self.assertFalse(tea_mode(''))
        self.assertFalse(tea_mode('不使用'))
        with self.assertRaises(ValueError): tea_mode('未知')
    def test_budget(self):
        b={'count':12,'ids':['1','','3','4','5','6'],'levels':{'1':10,'3':14,'5':11}}
        next_b=dict(b,ids=['1','','3','4','7','6'],levels={})
        self.assertEqual(allowances([b,next_b],[12,12],2),[[1,0,1,0,0,0],[0]*6])
        self.assertEqual(allowances([b,next_b],[2,2],5),[[0]*6]*2)
        self.assertEqual(allowances([b,next_b],[12,12],0),[[0]*6]*2)
        with self.assertRaises(ValueError): allowances([b,next_b],[12,12],1)
    def test_lv15(self):
        self.assertFalse(milestones([{'从者':'A','从者ID':'1','本段到达等级':'Lv.15'}]))
    def test_same_setup_and_segments(self):
        b1={'count':50,'ids':['1','','3','4','5','6'],'names':['A','助战','C','D','E','F'],
            'levels':{'1':10},'tea':'不使用','empty':[],'manual':[['1','A','','','']],
            'team':{'onFieldSvts':[{'svtId':1}],'backupSvts':[{'svtId':4}]}}
        b2=dict(b1,levels={})
        b3=dict(b1,levels={'1':11},team={'onFieldSvts':[{'svtId':1}],'backupSvts':[{'svtId':9}]})
        b4=dict(b3,levels={},team={'onFieldSvts':[{'svtId':1}],'backupSvts':[{'svtId':10}]})
        self.assertTrue(same_setup(b1,b2))
        self.assertFalse(same_setup(b1,dict(b2,tea='使用')))
        segs=build_segments([b1,b2,b3,b4],[50,50,50,50],budget=2,allow_merge=True,start_batch=3)
        self.assertEqual(len(segs),3)
        self.assertEqual(segs[0]['batch_nums'],[3,4])
        self.assertEqual(segs[0]['count'],100)
        self.assertEqual(segs[0]['bbc_grants'],[1,0,0,0,0,0])
        self.assertEqual(segs[0]['post_feed'],[])
        self.assertEqual(segs[1]['batch_nums'],[5])
        self.assertEqual(segs[1]['post_feed'],[{'slot':0,'svt_id':'1','name':'A','level':11}])
        self.assertEqual(segs[2]['batch_nums'],[6])
        self.assertEqual(segs[2]['bbc_grants'],[0]*6)
        # Budget 0 and allow_merge=False keep batches unmerged
        segs_zero=build_segments([b1,b2],[50,50],budget=0)
        self.assertEqual(len(segs_zero),2)
        self.assertEqual(segs_zero[0]['bbc_grants'],[0]*6)
        segs_nomerge=build_segments([b1,b2],[50,50],budget=1,allow_merge=False)
        self.assertEqual(len(segs_nomerge),2)
        self.assertEqual(len(segs_nomerge[0]['post_feed']),1)
        # Over 999 runs refuses to merge beyond BBC cap
        segs_cap=build_segments([dict(b1,count=600),dict(b2,count=500)],[600,500],budget=1)
        self.assertEqual(len(segs_cap),2)
        self.assertEqual(len(segs_cap[0]['post_feed']),1)
        with self.assertRaises(ValueError): build_segments([b1,b2,b3,b4],[50,50,50,50],budget=1)
    def test_real_csv_segments(self):
        import hashlib
        if not rotation.CSV.exists(): self.skipTest('本地数据表 data/羁绊轮换.csv 未提供')
        if hashlib.sha256(rotation.CSV.read_bytes()).hexdigest()!='97e0f3076e2301f44ebd465b64f374d7bd7731b921f77c17ada075ed1af4bc23':
            self.skipTest('仅用于原始 26 批回归样本')
        bs=rotation.plan(rotation.CSV)
        segs=build_segments(bs,[b['count'] for b in bs],budget=5)
        self.assertEqual(len(segs),23)
        by_first={s['first_batch_num']:s for s in segs}
        self.assertEqual(by_first[3]['batch_nums'],[3,4])
        self.assertEqual(by_first[3]['count'],77)
        self.assertEqual(by_first[3]['bbc_grants'],[1,0,0,0,0,0])
        self.assertEqual(by_first[3]['post_feed'],[])
        self.assertEqual(by_first[5]['batch_nums'],[5,6])
        self.assertEqual(by_first[5]['count'],153)
        self.assertEqual(by_first[5]['post_feed'],[])
        self.assertEqual(by_first[8]['batch_nums'],[8])
        self.assertEqual(by_first[8]['post_feed'],[{'slot':0,'svt_id':'103700','name':'红阎魔','level':12}])
        self.assertEqual(by_first[10]['batch_nums'],[10,11])
        self.assertEqual(by_first[10]['count'],102)
        self.assertEqual(by_first[10]['post_feed'],[])
        self.assertEqual(by_first[13]['batch_nums'],[13])
        self.assertEqual(by_first[13]['post_feed'],[{'slot':0,'svt_id':'103700','name':'红阎魔','level':14}])
    def test_spinboxes(self):
        bbc=Mock()
        bbc.state.return_value=('idle','',1)
        bbc.o.ImageGrab.grab.return_value=Image.new('RGB',(800,580),'white')
        bbc.read.return_value='0'
        set_fire(bbc,{'ids':['1','','3','4','5','6']},[2,0,0,0,0,0])
        bbc.put.assert_called_once_with(1,'2')
        self.assertEqual(bbc.click.call_count,5)
        for bad in ([6,0,0,0,0,0],[-1,0,0,0,0,0],[True,0,0,0,0,0]):
            with self.assertRaises(ValueError): set_fire(bbc,{'ids':['1','','3','4','5','6']},bad)

