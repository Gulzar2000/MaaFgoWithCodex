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
        im=np.zeros((720,1280,3),np.uint8)
        for i,x in enumerate(grand.CENTERS):
            im[267:353,x-76:x+76]=face
            self.assertFalse(e.right(im,i))
            im[324:350,x+69:x+92]=e.marks['star']
            self.assertTrue(e.right(im,i))
            im[267:353,x-76:x+50]=0
            self.assertFalse(e.right(im,i))

    def test_no_start_on_wrong_page(self):
        a=Mock()
        e=grand.Editor(a,[None]*3)
        a._shot.return_value=np.zeros((720,1280,3),np.uint8)
        with patch.object(bbc,'state',return_value=('idle','',1)),patch.object(bbc.o,'foreground',return_value=True):
            with self.assertRaises(RuntimeError): e.click(1160,674)
            a.controller.post_click.assert_not_called()
