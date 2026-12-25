import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import bbc
import flex
import rotation
import route


class FlexTests(unittest.TestCase):
    def setUp(self):
        self.page = dict(server='CH', assistIdx=1, servant_0_name='主力',
                         servant_1_name='助战', servant_2_name='原从者',
                         round1_turns=1, round1_turn0_skill=[1, 4, [6,1], [11,1]],
                         round1_turn0_np=[1], usedServant=[0,2])
        self.people = {name:dict(SN=str(i)) for i,name in enumerate(['主力','甲','乙'],1)}
        self.batches = [dict(ids=['1','',sid,'4','5','6'], manual=[],
                             team=dict(onFieldSvts=[{}, {}, dict(grandSvt=False)]))
                        for sid in ('2','3')]

    def test_only_third_changes(self):
        a,b = self.batches
        self.assertFalse(rotation.compatible(a,b))
        self.assertTrue(rotation.compatible(a,b,True))
        pages = flex.profiles(self.page,self.people,self.batches)
        self.assertEqual(pages,[dict(self.page,servant_2_name=n) for n in ('甲','乙')])
        self.assertEqual(self.page[flex.THIRD],'原从者')
        b['ids'][0]='4'
        self.assertFalse(rotation.compatible(a,b,True))
        with self.assertRaises(ValueError):
            flex.profiles(self.page,self.people,self.batches)

    def test_no_ambiguous_or_manual(self):
        with self.assertRaises(ValueError):
            flex.profiles(self.page,dict(self.people,重复=dict(SN='2')),self.batches)
        self.batches[0]['team']['onFieldSvts'][2]['grandSvt']=True
        with self.assertRaises(ValueError):
            flex.profiles(self.page,self.people,self.batches)

    def test_unsupported(self):
        for key,value in [('turn0_skill',[7]),('turn0_skill',[[12,1,4]]),
                          ('turn0_skill',[[5,3]]),('turn0_np',[3]),
                          ('turn0_condition',[1]),('turn0_strategy',[1]),('extraSkill',[9])]:
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                flex.validate({**self.page,'round1_'+key:value})

    @patch("live_log._launch", new=lambda: (lambda data: None, lambda: None))
    def test_chain_orders_sync_before_reentry(self):
        events=[]
        def execute(action,*args):
            events.append(action)
            return 0
        with tempfile.TemporaryDirectory() as tmp:
            for i,b in enumerate(self.batches):
                b.update(start=i+1,end=i+1,count=1,names=['']*6,levels={},tea='',empty=[])
            with (patch.object(rotation,'BASE',Path(tmp)),
                  patch.object(rotation,'plan',return_value=self.batches),
                  patch.object(rotation.subprocess,'run'),patch.object(rotation.items,'set_fire'),
                  patch.object(bbc,'lock'),patch.object(bbc,'state',return_value=('idle','',42)),
                  patch.object(bbc.o,'foreground',return_value=True),patch.object(route,'load'),
                  patch.object(route,'return_to_support',side_effect=lambda *a:events.append('support')),
                  patch.object(route,'advance',side_effect=lambda *a,**kw:events.append('route')),
                  patch.object(bbc,'execute',side_effect=execute),patch('builtins.input',return_value='CHAIN'),
                  patch.object(flex,'Sync') as sync,
                  patch.object(sys,'argv',['rotation','chain','--route','test','--batch','1','--through','2','--flex-third'])):
                sync.return_value.original=self.page
                sync.return_value.servants=self.people
                sync.return_value.apply.side_effect=lambda n,p:events.append(p[flex.THIRD])
                rotation.main()
                self.assertEqual(events,['甲','run','dismiss','乙','route','support','run'])
