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
