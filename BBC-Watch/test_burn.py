import unittest
from unittest.mock import patch, Mock
from pathlib import Path
from PIL import Image
import burn
import bbc


def screen(*keys):
    im = Image.new('RGB', (1280, 720))
    for key in keys:
        im.paste(burn.template(key), burn.BOX[key])
    return im


class BurnTests(unittest.TestCase):
    def test_full_requires_both(self):
        for keys in [(), ('full',), ('enter',), burn.LIST]:
            self.assertFalse(burn.overflow(screen(*keys)))
        self.assertTrue(burn.overflow(screen('full','enter')))
        self.assertTrue(burn.blocked(screen('confirm')))
        self.assertTrue(burn.blocked(screen('shop')))

    def test_reject_wrong_tab_or_partial_selection(self):
        for key in burn.SELECTED:
            im = screen(*(k for k in burn.SELECTED if k!=key))
            with self.assertRaises(burn.BurnError):
                burn.require(im,*burn.SELECTED)

    def test_replay(self):
        self.replay(False)
        self.replay(True)

    def test_qp_limit(self):
        self.replay(False, qp=True)
        for missing in burn.QP_LIMIT:
            with self.assertRaises(burn.BurnError):
                burn.require(screen(*(k for k in burn.QP_LIMIT if k != missing)), *burn.QP_LIMIT)

    def replay(self, filtered, real=False, qp=False):
        scenes = {
            'full': ('full','enter'),
            'filtered': (*burn.LIST,'grey','disabled','active'),
            'reset': ('filter','reset','apply'),
            'shop': (*burn.LIST,'grey','disabled','plain','top'),
            'allsel2': burn.SELECTED,
            'bulk': burn.CONFIRM,
            'result': ('confirm','done','ok'),
            'after': (*burn.LIST,'grey','disabled'),
            'return2': ('workshop','link','close'),
        }
        steps = ['full'] + (['filtered','reset','reset'] if filtered else []) + [
            'shop','allsel2','bulk','result','after','return2']
        expected = [(345,474)] + ([(981,128),(222,634),(1052,634)] if filtered else []) + [
            (1154,672),(840,628),(640,628),(99,42),(99,42)]
        if qp:
            scenes['qp'] = burn.QP_LIMIT
            scenes['result'] = ('confirm', 'qp_done', 'ok')
            steps.insert(steps.index('result'), 'qp')
            expected.insert(expected.index((640,628)), (927,560))
        def frame():
            if real:
                with Image.open(Path('debug')/(steps[0]+'.png')) as im:
                    return im.convert('RGB')
            return screen(*scenes[steps[0]])
        def adb(cmd):
            if 'tap ' in cmd:
                self.assertEqual(tuple(map(int,cmd.split()[-2:])),expected.pop(0))
                steps.pop(0)
            if 'MOVE 964 700' in cmd:
                steps.pop(0)
        record = Mock()
        with patch.object(burn.o,'frame',frame), patch.object(burn.o,'adb',adb), patch.object(
                burn.o,'foreground',return_value=True), patch('time.sleep'), patch.object(
                bbc,'state',return_value=('idle','',42)):
            burn.clean(42,record)
        self.assertFalse(steps or expected)
        self.assertEqual([c.args[0] for c in record.call_args_list],
                         ['burn_start','burn_pending','burn_complete'])

    @unittest.skipUnless(Path('debug/allsel2.png').exists(),'本地实测截图不分发')
    def test_local_replay(self):
        self.replay(False,True)
        self.replay(True,True)

    def test_resume_requires_progress(self):
        with patch.object(bbc,'state',return_value=('halt','',42)), patch.object(
                burn.o,'frame',return_value=screen('full','enter')), patch.object(
                bbc,'dismiss_stop_dialog',return_value=True), patch.object(
                bbc,'read_remaining_count',return_value=3), patch.object(burn,'clean') as clean:
            with self.assertRaises(burn.BurnError):
                burn.resume(42,{},None,Mock(),3)
            clean.assert_not_called()

    def test_monitor_intercepts(self):
        with patch.object(bbc,'bounded_check',return_value=('halt','',42,{},None)), patch(
                'watch.capture',return_value=screen('full','enter')):
            self.assertEqual(bbc.wait_with_monitor(42,10,detect_full=True)[1],'inventory')

    def test_resume_same_route(self):
        with patch.object(bbc,'state',side_effect=[('running','',42),('idle','',42)]), patch.object(
                burn.o,'frame',return_value=screen('full','enter')), patch.object(
                bbc,'dismiss_stop_dialog',return_value=True), patch.object(
                bbc,'read_remaining_count',return_value=2), patch.object(burn,'clean'), patch(
                'route.advance') as advance, patch.object(burn.o,'foreground',return_value=True), patch.object(
                bbc,'execute',return_value=0) as execute:
            refs,budget,record,verify = {},Mock(),Mock(),Mock()
            self.assertEqual(burn.resume(42,refs,budget,record,3,verify),2)
            advance.assert_called_once_with(refs,budget,record,start='quest')
            verify.assert_called_once()
            self.assertEqual([c.args for c in execute.call_args_list],[('stop',),('start',2)])

    @unittest.skipUnless(Path('debug/reentered.png').exists(),'本地实测截图不分发')
    def test_daily_return(self):
        import route, refill
        with Image.open('debug/daily.png') as im:
            daily = im.convert('RGB')
        with Image.open('debug/reentered.png') as im:
            support = im.convert('RGB')
        refs = {'confirm': []}
        for key, source in [('quest',daily),('support',support)]:
            refs[key] = [route.normalized(source).crop(rect) for rect in route.STEPS[key][0]]
        shots = [daily,daily,support,support,support,support,support]
        with patch.object(route.o,'frame',side_effect=shots), patch.object(route.o,'adb') as adb, patch.object(
                refill,'guard'), patch('time.sleep'), patch.object(route,'formation',return_value=True):
            route.advance(refs,start='quest')
            self.assertEqual(adb.call_count,2)

    def test_ai_cannot_sell(self):
        from test_recovery import FakeAdapter, FakeClient
        import recovery, tempfile
        adapter = FakeAdapter(screen_size=(1280,720))
        adapter._img = screen('full','enter')
        with tempfile.TemporaryDirectory() as d:
            ctx = recovery.RecoveryContext(mode='watch', event='halt', detail='', quest_hint='test')
            client = FakeClient([])
            result = recovery.RecoveryRunner(ctx,adapter=adapter,client=client,log_root=Path(d)).run()
            self.assertEqual(result.status,'inventory')
            self.assertEqual(adapter.calls,[])

    def test_bordered_overflow_and_blank_wait(self):
        import numpy as np
        rng=np.random.default_rng(17)
        base=Image.fromarray(rng.integers(40,200,(720,1280,3),dtype=np.uint8))
        for key in ('full','enter'):
            base.paste(burn.template(key),burn.BOX[key])
        bordered=Image.new('RGB',(1600,720),(0,0,0))
        bordered.paste(base,(160,0))
        self.assertTrue(burn.overflow(bordered))
        blank=Image.new('RGB',(1280,720),(0,0,0))
        with patch.object(burn.o,'frame',side_effect=[blank,base]), patch('time.sleep'):
            im=burn.wait('full','enter',seconds=5)
            self.assertEqual(im.size,(1280,720))
