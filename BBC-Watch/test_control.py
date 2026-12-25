import unittest, tempfile, sys
from unittest.mock import patch
from PIL import Image
import bbc, route, rotation
from pathlib import Path

class ControlTests(unittest.TestCase):
    def test_delayed_idle(self):
        states=[('complete','',42),('running','',42),('unknown','',None),('idle','',42)]
        with patch.object(bbc,'state',side_effect=states),patch.object(bbc,'o') as obs,patch.object(bbc,'u') as ui,patch.object(bbc.time,'sleep'):
            obs.windows.return_value=[123]
            obs.title.return_value='脚本停止'
            obs.classify.return_value='complete'
            self.assertEqual(bbc.execute('dismiss'),0)
            ui.PostMessageW.assert_called_once_with(123,16,0,0)
    def test_cli(self):
        with patch.object(bbc,'state',return_value=('idle','',42)),patch.object(bbc,'click') as tap:
            for n in [0,-1,1000,None]:
                with self.assertRaises(ValueError): bbc.execute('start',n)
            tap.assert_not_called()
        with patch.object(bbc,'state',return_value=('complete','ok',42)):
            self.assertEqual(bbc.wait(42,1),0)
            self.assertNotEqual(bbc.wait(43,1),0)
        with patch.object(bbc,'state',return_value=('halt','fail',42)):
            self.assertNotEqual(bbc.wait(42,1),0)
    def test_route(self):
        import numpy as np
        rng=np.random.default_rng(5)
        im=Image.fromarray(rng.integers(100,240,(524,932,3),dtype=np.uint8))
        refs={step:[im.crop(r) for r in boxes] for step,(boxes,_) in route.STEPS.items()}
        self.assertTrue(route.matches(im,'quest',refs))
        im.paste('black',(566,131,577,146))
        self.assertFalse(route.matches(im,'quest',refs))
        with self.assertRaises(ValueError): route.directory('../abc')
    @patch("live_log._launch", new=lambda: (lambda data: None, lambda: None))
    def test_chain(self):
        import csv
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'input.csv'
            with path.open('w',encoding='utf8',newline='') as f:
                out=csv.writer(f)
                out.writerow('起始局 结束局 位置 从者 从者ID 普通礼装 冠位礼装 战斗形象 茶壶'.split())
                for n in (1,3):
                    for i in range(1,7):
                        out.writerow([n,n+1,i,'助战' if i==2 else '红阎魔','' if i==2 else '103700','检查报告 · 满破','迦勒底午茶时光 · 满破' if i==1 else '','',''])
            a,b=rotation.plan(path)
            self.assertEqual(a['team']['backupSvts'][0]['equip1']['id'],9407850)
            self.assertTrue(rotation.compatible(a,b))
            self.assertFalse(rotation.compatible(a,dict(b,manual=[])))
            with patch.object(rotation.items,'set_fire'),patch.object(rotation,'BASE',Path(d)),patch.object(rotation.subprocess,'run'),patch.object(bbc,'lock'),patch.object(bbc,'state',return_value=('idle','',42)),patch.object(bbc.o,'foreground',return_value=True),patch.object(route,'load'),patch.object(route,'return_to_support'),patch.object(route,'advance') as nav,patch.object(bbc,'execute',return_value=0) as run,patch('builtins.input',return_value='CHAIN'),patch.object(sys,'argv',['rotation','chain','--csv',str(path),'--route','test','--batch','1','--through','2','--count','2']):
                rotation.main()
                self.assertEqual([x.args for x in run.call_args_list],[('run',2,43200),('dismiss',),('run',2,43200)])
                nav.assert_called_once()
                history=next((Path(d)/'plans').glob('*/history.jsonl'))
                lines=history.read_text(encoding='utf8').splitlines()
                history.write_text('\n'.join(lines[:2])+'\n',encoding='utf8')
                run.reset_mock()
                with patch.object(sys,'argv',sys.argv+['--resume-loot']),patch.object(route,'matches',return_value=True),patch.object(route.o,'frame'):
                    rotation.main()
                    self.assertEqual([x.args for x in run.call_args_list],[('run',2,43200)])
                    with self.assertRaises(RuntimeError): rotation.main()
                run.reset_mock()
                run.return_value=2
                with self.assertRaises(RuntimeError): rotation.main()
                run.assert_called_once()
    @patch("live_log._launch", new=lambda: (lambda data: None, lambda: None))
    def test_chain_dream_merge_and_inter_batch_feed(self):
        import csv, json
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'input.csv'
            with path.open('w',encoding='utf8',newline='') as f:
                out=csv.writer(f)
                out.writerow('起始局 结束局 位置 从者 从者ID 普通礼装 冠位礼装 战斗形象 茶壶 本段到达等级'.split())
                batches=[
                    (1,2,'101800','阿蒂拉','Lv.10'),
                    (3,4,'101800','阿蒂拉',''),
                    (5,6,'100800','齐格飞','Lv.11'),
                    (7,8,'103000','铃鹿御前',''),
                ]
                for s,e,b6_id,b6_name,lv in batches:
                    for i in range(1,7):
                        if i==1:
                            svt,sid,g,m_lv='红阎魔','103700','迦勒底午茶时光 · 满破',lv
                        elif i==2:
                            svt,sid,g,m_lv='助战','','',''
                        elif i==3:
                            svt,sid,g,m_lv='山南敬助','105500','',''
                        elif i==4:
                            svt,sid,g,m_lv='忒修斯','105800','',''
                        elif i==5:
                            svt,sid,g,m_lv='吉尔·德·雷','102200','',''
                        else:
                            svt,sid,g,m_lv=b6_name,b6_id,'',''
                        out.writerow([s,e,i,svt,sid,'检查报告 · 满破',g,'','',m_lv])
            with patch.object(rotation.items,'set_fire') as sf,patch.object(rotation,'BASE',Path(d)),patch.object(rotation.subprocess,'run') as subrun,patch.object(bbc,'lock'),patch.object(bbc,'state',return_value=('idle','',42)),patch.object(bbc.o,'foreground',return_value=True),patch.object(route,'load'),patch.object(route,'return_to_support'),patch.object(route,'advance') as nav,patch.object(bbc,'execute',return_value=0) as run,patch('builtins.input',return_value='CHAIN'),patch.object(sys,'argv',['rotation','chain','--csv',str(path),'--route','test','--batch','1','--through','4','--dream-budget','2']):
                rotation.main()
                # Batches 1+2 merged -> 4 runs; Batch 3 -> 2 runs (post_feed Lv.11); Batch 4 -> 2 runs
                self.assertEqual([x.args for x in run.call_args_list],[('run',4,43200),('dismiss',),('run',2,43200),('dismiss',),('run',2,43200)])
                self.assertEqual(nav.call_count,2)
                self.assertEqual([c.args[2] for c in sf.call_args_list],[[1,0,0,0,0,0],[1,0,0,0,0,0],[0,0,0,0,0,0]])
                modes=[c.args[0][5] for c in subrun.call_args_list]
                self.assertEqual(modes,['check','form','form','dream_fire','form'])
                df_call=[c.args[0] for c in subrun.call_args_list if c.args[0][5]=='dream_fire'][0]
                self.assertTrue(df_call[6].endswith('003.json'))
                self.assertEqual(json.loads(df_call[8]),[{'slot':0,'svt_id':'103700','name':'红阎魔','level':11}])
                plan_dirs=list((Path(d)/'plans').iterdir())
                history=(plan_dirs[0]/'history.jsonl').read_text(encoding='utf8')
                self.assertIn('dream_pending',history)
                self.assertIn('dream_complete',history)

