import unittest
from unittest.mock import patch,Mock
from pathlib import Path
import tempfile
import cv2
import numpy as np
import grand, bbc, route, rotation
from PIL import Image

class GrandTests(unittest.TestCase):
    def test_shutdown_uses_process(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            exe=root/'dist/BBchannel64/BBchannel.exe'
            (root/'UIsettings.json').write_text('{"shutdown":1}')
            with patch.object(bbc.o,'ORIGINAL',exe),patch.object(bbc.o,'pid',return_value=12),patch.object(bbc.o,'executable',return_value=exe):
                self.assertEqual(bbc.json_read_shutdown(123),1)
            with patch.object(bbc.o,'executable',return_value=None):
                with self.assertRaises(RuntimeError): bbc.json_read_shutdown(123)

    def test_support_second(self):
        im=Image.new('RGB',(932,524),'black')
        boxes=route.STEPS['support'][0]
        for rect in boxes: im.paste('white',rect)
        refs={'support':[im.crop(r) for r in boxes]}
        for l,t,r,b in boxes[1:]:
            im.paste('black',(l,t,r,b))
            im.paste('white',(l,t+145,r,b+145))
        self.assertEqual(route.target(im,'support',refs),(424,369))
        im.paste('black',boxes[0])
        self.assertIsNone(route.target(im,'support',refs))

    def test_manual(self):
        t=rotation.plan(rotation.BASE/'data/example.csv')[0]['team']['onFieldSvts']
        self.assertEqual(t[0]['grandTargets'],[None,None,dict(id=9403520,mlb=True)])
        self.assertNotIn('grandTargets',t[1])

    def test_slots(self):
        a=Mock()
        rng=np.random.default_rng(37)
        face=rng.integers(0,256,(86,152,3),dtype=np.uint8)
        a._load_equip_template.return_value=('test',face)
        e=grand.Editor(a,[{'id':i,'mlb':True} for i in range(3)])
        self.assertIsNone(e.targets[1])
        im=np.zeros((720,1280,3),np.uint8)
        for i in (0,2):
            x=grand.CENTERS[i]
            im[267:353,x-76:x+76]=face
            self.assertFalse(e.right(im,i))
            im[324:350,x+69:x+92]=e.marks['star']
            self.assertTrue(e.right(im,i))
            im[267:353,x-76:x+50]=0
            self.assertFalse(e.right(im,i))
        # Middle fixed bond CE slot is always ignored.
        self.assertTrue(e.right(im,1))

    def test_middle_bond_slot_ignored_and_protected(self):
        csv_text=(
            '起始局,结束局,位置,从者,从者ID,普通礼装,牵绊礼装,冠位礼装,战斗形象,茶壶,本段到达等级\n'
            '1,1,1,红阎魔,103700,其它五星,检查报告 · 满破,迦勒底午茶时光 · 满破,,,\n'
            '1,1,2,助战,,,,,,,,\n'
            '1,1,3,山南敬助,105500,,检查报告 · 满破,,,,\n'
            '1,1,4,吉尔·德·雷,102200,,,,,,\n'
            '1,1,5,美杜莎,105600,,,,,,\n'
            '1,1,6,忒修斯,105800,,,,,,\n'
        )
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'bond.csv'
            path.write_text(csv_text,encoding='utf-8')
            slots=rotation.plan(path)[0]['team']['onFieldSvts']
            self.assertTrue(slots[0]['grandSvt'])
            self.assertEqual(slots[0]['grandTargets'],[None,None,{'id':9403520,'mlb':True}])
            self.assertFalse(slots[2]['grandSvt'])
            self.assertNotIn('grandTargets',slots[2])
        a=Mock()
        e=grand.Editor(a,[None,{'id':999,'mlb':False},None])
        self.assertIsNone(e.targets[1])
        with self.assertRaises(RuntimeError):
            e.replace(1)
        orig=np.zeros((720,1280,3),np.uint8)
        changed=orig.copy()
        changed[280:330,600:680]=200
        e._protect_fixed(orig,orig)
        with self.assertRaises(RuntimeError):
            e._protect_fixed(changed,orig)

    def test_no_start_on_wrong_page(self):
        a=Mock()
        e=grand.Editor(a,[None]*3)
        a._shot.return_value=np.zeros((720,1280,3),np.uint8)
        with patch.object(bbc,'state',return_value=('idle','',1)),patch.object(bbc.o,'foreground',return_value=True):
            with self.assertRaises(RuntimeError): e.click(1160,674)
            a.controller.post_click.assert_not_called()

    def test_bottom_row_card_click_requires_list_page(self):
        a=Mock()
        a.controller.post_click.return_value.wait.return_value.succeeded=True
        e=grand.Editor(a,[None]*3)
        blank=np.zeros((720,1280,3),np.uint8)
        reward_page=blank.copy()
        tpl=e.marks['reward']
        x,y=grand.MARKS['reward']
        reward_page[y:y+tpl.shape[0],x:x+tpl.shape[1]]=tpl
        with (patch.object(bbc,'state',return_value=('idle','',1)),
              patch.object(bbc.o,'foreground',return_value=True),
              patch.object(grand.time,'sleep')):
            a._shot.return_value=blank
            with self.assertRaises(RuntimeError):
                e.click(145,660,page='reward')
            a.controller.post_click.assert_not_called()
            a._shot.return_value=reward_page
            e.click(145,660,page='reward')
            e.click(1110,660,page='reward')
            self.assertEqual(a.controller.post_click.call_count,2)
            with self.assertRaises(RuntimeError):
                e.click(1160,674)
            self.assertEqual(a.controller.post_click.call_count,2)
