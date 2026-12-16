import unittest
from unittest.mock import patch,Mock
from PIL import Image
import route,refill,items

def dialog(*keys):
    im=Image.new('RGB',(1280,720))
    for key in keys:
        im.paste(refill.template(key),refill.POSITIONS[key])
    return im

def modal():
    return dialog('fruit','quantity','digit','question','decide')

class ReentryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(refill.time,'sleep'))
        self.enterContext(patch.object(refill,'guard'))
        self.adb=self.enterContext(patch.object(refill.o,'adb'))
        self.frame=self.enterContext(patch.object(refill.o,'frame'))
        self.record=Mock()
        self.header=dialog('header')
        self.row=dialog('header','blue')

    def test_once(self):
        self.frame.side_effect=[self.header,self.row,self.row,modal(),modal()]
        budget=refill.Budget(2)
        budget.refill(self.record)
        self.assertEqual(self.adb.call_count,3)
        self.assertTrue(budget.pending)
        with self.assertRaises(RuntimeError): budget.refill(self.record)
        self.assertEqual(self.adb.call_count,3)
        budget.finish(self.record)
        self.assertEqual((budget.remaining,budget.used),(1,1))
        self.assertEqual([c.args for c in self.record.call_args_list],[('blue_pending',1),('blue_complete',1)])

    def test_zero(self):
        with self.assertRaises(RuntimeError): refill.Budget().refill(self.record)
        self.adb.assert_not_called()

    def test_copper_only(self):
        row=dialog('header','copper')
        confirm=modal()
        confirm.paste(refill.template('copper'),(319,116))
        self.assertFalse(refill.seen(modal(),'copper_confirm'))
        self.assertFalse(refill.seen(confirm,'fruit'))
        self.frame.side_effect=[self.header,row,row,confirm,confirm]
        budget=refill.Budget(1,kind='copper')
        budget.refill(self.record)
        budget.finish(self.record)
        self.assertEqual(budget.remaining,0)
        self.assertEqual(self.adb.call_args_list[1].args[0],'shell:input tap 374 497')
        self.assertEqual([c.args for c in self.record.call_args_list],[('copper_pending',0),('copper_complete',0)])
        with self.assertRaises(RuntimeError): budget.refill(self.record)

    def test_copper_refuses_blue_dialog(self):
        self.frame.side_effect=[dialog('header','copper')]*3+[modal()]
        with self.assertRaises(RuntimeError): refill.Budget(1,kind='copper').refill(self.record)
        self.record.assert_not_called()
        self.assertEqual(self.adb.call_count,1)

    def test_modified_quantity(self):
        bad=modal()
        bad.paste('black',(740,355,762,387))
        self.frame.side_effect=[self.row]*3+[modal(),bad]
        with self.assertRaises(RuntimeError): refill.Budget(1).refill(self.record)
        self.assertEqual(self.adb.call_count,1)

    def test_wrong_apple(self):
        self.frame.side_effect=[self.header,self.header]
        with self.assertRaises(RuntimeError): refill.Budget(1).refill(self.record)
        self.assertIn('swipe',self.adb.call_args.args[0])
        self.record.assert_not_called()

    def test_full_route(self):
        refs={}
        frames=[]
        for index,(step,(boxes,_)) in enumerate(route.STEPS.items()):
            im=Image.new('RGB',(932,524))
            for box in boxes: im.paste((50+index*35,100,130),box)
            refs[step]=[im.crop(box) for box in boxes]
            if step=='confirm':
                frames.extend([self.header,self.header,self.row,self.row,modal(),modal()])
            frames.extend([im,im])
        frames.append(im)
        self.frame.side_effect=frames
        budget=refill.Budget(1)
        with patch.object(route,'formation',return_value=True):
            route.advance(refs,budget,self.record)
        self.assertEqual(self.adb.call_count,8)
        self.assertEqual(budget.used,1)

    def test_first_support(self):
        b=Mock()
        b.state.return_value=('idle','',1)
        b.o.ImageGrab.grab.return_value=Image.new('RGB',(800,580),'white')
        b.read.return_value='0'
        batch={'ids':['','2','3','4','5','6']}
        items.set_fire(b,batch,[0,1,0,0,0,0])
        b.put.assert_called_once_with(1,'1')
        self.assertEqual(b.click.call_args_list[0].args[1],388)
        with self.assertRaises(RuntimeError): items.set_fire(b,batch,[1,0,0,0,0,0])
