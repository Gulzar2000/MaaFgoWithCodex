import unittest
from unittest.mock import patch
import live_log


class LiveLogTests(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        self.panel=live_log.Progress('test',3146,self.rows.append)

    def test_long_log_and_partial_batch(self):
        p=self.panel
        p.begin('第 25 批',543,34)
        for _ in range(500):
            p.show('编队','长日志'*30)
        p.complete()
        p.begin('第 26 批',561,18)
        p.remaining(13)
        self.assertEqual(self.rows[-1]['progress'],'548/3146')
        for value in (True,-1,19,None,13):
            p.remaining(value)
        self.assertEqual(len(self.rows),504)

    def test_resume_and_merged(self):
        p=self.panel
        p.begin('第 2 批',39,9)
        self.assertEqual(p.done,30)
        p.complete()
        p.begin('第 3–4 批',108,69)
        self.assertEqual(p.done,39)
        p.remaining(1)
        p.complete()
        p.finish(True)
        self.assertEqual(p.done,108)
        self.assertTrue(self.rows[-1]['final'])
        self.assertFalse(self.rows[-1]['error'])

    def test_interruption_keeps_progress(self):
        with patch.object(live_log.sys,'platform','win32'), patch.object(live_log,'_launch',return_value=(self.rows.append,lambda:None)):
            with self.assertRaisesRegex(RuntimeError,'network'):
                with live_log.window('test',10) as p:
                    p.begin('1',10,10)
                    live_log.remaining(4)
                    raise RuntimeError('network')
        self.assertIsNone(live_log.current())
        self.assertTrue(self.rows[-1]['error'])
        self.assertEqual(self.rows[-1]['progress'],'6/10')
        self.assertIn('network',self.rows[-1]['line'])

    def test_unavailable_window_does_not_block(self):
        with patch.object(live_log,'_launch',side_effect=OSError('test')):
            with live_log.window('test',10) as p:
                p.begin('1',10,10)
                p.complete()
                p.finish(True)
                self.assertEqual(p.done,10)

    def test_pause_cancel_resume_and_closed(self):
        import threading
        rows=[]
        p=live_log.Progress('test',10,rows.append,allow_pause=True)
        self.assertEqual(p.pause_state,'running')
        p.begin('第 1 批',10,10)
        self.assertEqual(rows[-1]['pause_state'],'running')

        p.handle_command('pause')
        self.assertTrue(p.pause_requested())
        self.assertEqual(p.pause_state,'pending')
        self.assertEqual(rows[-1]['pause_state'],'pending')

        p.handle_command('cancel_pause')
        self.assertFalse(p.pause_requested())
        self.assertEqual(p.pause_state,'running')
        self.assertEqual(rows[-1]['pause_state'],'running')

        p.handle_command('pause')
        p.enter_pause('测试暂停')
        self.assertEqual(p.pause_state,'paused')
        self.assertEqual(rows[-1]['pause_state'],'paused')

        checks=iter([(False,'游戏未在前台'),(True,'')])
        errors=[]
        def waiter():
            try:
                p.wait_resume(on_resume_check=lambda: next(checks))
            except BaseException as exc:
                errors.append(exc)
        t=threading.Thread(target=waiter)
        t.start()
        p.handle_command('resume')
        t.join(timeout=1.5)
        self.assertTrue(t.is_alive())
        self.assertEqual(p.pause_state,'paused')
        self.assertTrue(rows[-1]['error'])
        self.assertIn('游戏未在前台',rows[-1]['line'])

        p.handle_command('resume')
        t.join(timeout=2.0)
        self.assertFalse(t.is_alive())
        self.assertEqual(errors,[])
        self.assertEqual(p.pause_state,'running')

        p.enter_pause('再次暂停')
        p.handle_command('closed')
        with self.assertRaisesRegex(RuntimeError,'窗口已关闭'):
            p.wait_resume()

    def test_elapsed_and_eta_tracking(self):
        rows=[]
        fake_now=[100.0]
        with patch.object(live_log.time,'monotonic',side_effect=lambda: fake_now[0]):
            p=live_log.Progress('test',2333,rows.append,allow_pause=True,target_runs=10)
            p.begin('第 1 批',10,10)
            self.assertEqual(rows[-1]['target_runs'],10)
            self.assertEqual(rows[-1]['session_done'],0)
            self.assertTrue(rows[-1]['timer_running'])

            fake_now[0]=160.0
            p.remaining(9)
            self.assertEqual(rows[-1]['session_done'],1)
            self.assertEqual(rows[-1]['elapsed_sec'],60.0)

            # Pausing freezes active elapsed time.
            fake_now[0]=170.0
            p.enter_pause('暂停中')
            self.assertFalse(rows[-1]['timer_running'])
            self.assertEqual(rows[-1]['elapsed_sec'],70.0)

            fake_now[0]=270.0  # 100s spent paused should not count
            p.handle_command('resume')
            p.wait_resume()
            self.assertTrue(rows[-1]['timer_running'])
            self.assertEqual(rows[-1]['elapsed_sec'],70.0)

            fake_now[0]=330.0
            p.complete()
            self.assertEqual(rows[-1]['session_done'],10)
            self.assertEqual(rows[-1]['elapsed_sec'],130.0)
            p.finish(True)
            self.assertFalse(rows[-1]['timer_running'])

        # sync_attached must not count already-completed runs as session_done
        rows2=[]
        p2=live_log.Progress('attach',2333,rows2.append,allow_pause=True,target_runs=431)
        p2.begin('第 3 批',140,69)
        p2.sync_attached(63,425)
        self.assertEqual(rows2[-1]['session_done'],0)
        self.assertEqual(rows2[-1]['target_runs'],425)
        p2.remaining(62)
        self.assertEqual(rows2[-1]['session_done'],1)
        self.assertEqual(rows2[-1]['target_runs'],425)
