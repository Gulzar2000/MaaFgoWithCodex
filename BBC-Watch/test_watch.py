import os, threading, time, unittest
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image
import observer as o
import watch as w

OK='页面0任务结束！\n已完成设定次数刷本任务！'
BAD='页面0任务结束！\n页面0未连接游戏设备，请先连接后再使用本功能！'
blank=Image.new('L',(84,29),255)
args=SimpleNamespace(hours=1,progress=600,still=180,image=False,local=False,retry=False)

class Tests(unittest.TestCase):
    def test_modal(self):
        other=next((h for h in o.windows() if o.u.IsWindowVisible(h)),None)
        if not other: self.skipTest('实窗测试需要可见桌面')
        # Use actual Win32 dialogs in the test process. Close only our own test windows.
        for body,expected in [(OK,'complete'),(BAD,'disconnected'),(OK+'异常','halt')]:
            name='脚本停止！(BBC Watch test)'
            thread=threading.Thread(target=lambda:o.u.MessageBoxW(None,body,name,0x30),daemon=True)
            thread.start()
            for i in range(60):
                time.sleep(.05)
                found=[h for h in o.windows() if o.pid(h)==os.getpid() and o.title(h)==name]
                if found: break
            self.assertEqual(len(found),1)
            try:
                with patch.object(o,'title',side_effect=lambda h:name if h==found[0] else 'BBchannel test'), \
                     patch.object(o,'executable',return_value=o.EXE),patch.object(o,'pid',return_value=os.getpid()), \
                     patch.object(o,'windows',side_effect=lambda parent=None:realwindows(parent) if parent else [found[0],other]):
                    self.assertEqual(o.observe()[0],expected)
            finally:
                o.u.PostMessageW(found[0],16,0,0)
                thread.join(2)

    def test_buttons(self):
        for name,status in [('start','idle'),('stop','running')]:
            im=Image.new('RGB',(800,580))
            with Image.open(o.ROOT/f'assets/UIimage/{name}.png') as src:
                im.paste(src.resize((100,100)),(337,465))
            with patch.object(o.ImageGrab,'grab',return_value=im):
                self.assertEqual(o.button(1)[0],status)

    def test_batch(self):
        b=w.Batch()
        self.assertIsNone(b.observe('idle',5,None,0,600))
        self.assertIsNone(b.observe('running',5,blank,1,600))
        self.assertIsNone(b.observe('running',5,blank,600,600))
        self.assertEqual(b.observe('running',5,blank,601,600),'no_progress')
        self.assertIsNone(b.observe('running',5,Image.new('L',blank.size),603,600))
        self.assertIsNone(b.observe('idle',5,None,605,600))
        self.assertEqual(b.observe('idle',5,None,615,600),'unexpected_idle')
        self.assertEqual(b.observe('running',6,blank,620,600),'replaced')

    def test_stall(self):
        b=w.Batch()
        self.assertIsNone(b.game(blank,0,180))
        self.assertEqual(b.game(blank,180,180),'stalled')
        self.assertIsNone(b.game(None,181,180))
        self.assertEqual(b.game(None,226,180),'device_lost')
        self.assertIsNone(b.observe('missing',None,None,1,600))
        self.assertEqual(b.observe('missing',None,None,31,600),'missing')

    def test_guard(self):
        im=Image.new('RGB',(1920,1080),'white')
        with Image.open(o.ROOT/'assets/battle/CH/reconnect.png') as src:
            im.paste(src,(1100,600))
            duplicate=im.copy()
            duplicate.paste(src,(1300,600))
        self.assertIsNone(o.retry_target(duplicate))
        self.assertEqual(o.retry_target(im),(1157,626))
        with patch.object(w,'bounded_check',return_value=('running','',5,{},None)),patch.object(o,'foreground',return_value=True),patch.object(o,'adb') as tap:
            with patch.object(w,'capture',return_value=duplicate):
                self.assertFalse(w.guarded_retry(im,5))
                tap.assert_not_called()
            with patch.object(w,'capture',return_value=im):
                self.assertTrue(w.guarded_retry(im,5))
                tap.assert_called_once_with('shell:input tap 1157 626')

    def test_dispatch(self):
        for event,calls in [('complete',0),('disconnected',1),('halt',1)]:
            with patch.object(o,'observe',return_value=('alive','',5)),patch.object(w,'bounded_check',return_value=(event,'',5,{},None)),patch.object(w,'diagnose',return_value={'action':'hold'}) as diag:
                self.assertEqual(w.monitor(args),calls)
                self.assertEqual(diag.call_count,calls)

realwindows=o.windows
if __name__=='__main__':
    unittest.main()

