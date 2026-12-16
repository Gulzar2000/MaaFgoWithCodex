import csv
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import bbc
import recovery
import rotation
import route
import watch


def _decision(action, *, x=None, y=None, x2=None, y2=None, duration_ms=None, seconds=None,
              quest_status='in_progress', reason='test', screen_summary='screen', next_step='next'):
    return {
        'action': action,
        'x': x,
        'y': y,
        'x2': x2,
        'y2': y2,
        'duration_ms': duration_ms,
        'seconds': seconds,
        'reason': reason,
        'screen_summary': screen_summary,
        'quest_status': quest_status,
        'next_step': next_step,
    }


class FakeAdapter:
    def __init__(self, *, bbc_states=None, screen_size=(2560, 1440), fg=True, on_confirm=False, remaining=12):
        self.bbc_states = list(bbc_states or [('running', '', 42)])
        self.screen_size = screen_size
        self.fg = fg
        self.on_confirm = on_confirm
        self.remaining = remaining
        self.calls = []
        self._img = Image.new('RGB', screen_size, (30, 50, 90))

    def capture_screen(self):
        return self._img.copy(), self.screen_size, self.fg

    def bbc_status(self):
        if len(self.bbc_states) > 1:
            return self.bbc_states.pop(0)
        return self.bbc_states[0]

    def tap(self, x, y, size):
        self.calls.append(('tap', x, y, size))

    def long_press(self, x, y, duration_ms, size):
        self.calls.append(('long_press', x, y, duration_ms, size))

    def press_back(self):
        self.calls.append(('back',))

    def swipe(self, x1, y1, x2, y2, duration_ms, size):
        self.calls.append(('swipe', x1, y1, x2, y2, duration_ms, size))

    def wait(self, seconds):
        self.calls.append(('wait', seconds))

    def restart_game(self):
        self.calls.append(('restart_game',))

    def stop_bbc(self):
        self.calls.append(('stop_bbc',))
        self.bbc_states = [('idle', '', 42)]

    def dismiss_bbc(self):
        self.calls.append(('dismiss_bbc',))
        self.bbc_states = [('idle', '', 42)]
        return True

    def read_remaining_count(self, fallback=None):
        self.calls.append(('read_remaining_count', fallback))
        return self.remaining if self.remaining is not None else fallback

    def run_reenter(self, ctx):
        self.calls.append(('run_reenter', ctx.route_name))
        self.on_confirm = True
        return '已执行自动重进（start=quest）'

    def run_form(self, ctx):
        self.calls.append(('run_form', str(ctx.batch_path)))
        return '已重新完成自动编队'

    def resume_bbc(self, ctx, count):
        runs = count if count is not None else self.remaining
        self.calls.append(('resume_bbc', runs))
        self.bbc_states = [('running', '', 42)]
        return runs

    def on_formation_confirm_page(self, im):
        return self.on_confirm


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.payloads = []

    def decide(self, payload, image_path, history):
        self.payloads.append((payload, image_path))
        if not self.script:
            raise AssertionError('FakeClient ran out of scripted decisions')
        return self.script.pop(0)


class FakeClock:
    def __init__(self, step=1.0):
        self.now = 0.0
        self.step = step

    def __call__(self):
        val = self.now
        self.now += self.step
        return val


class RecoveryTests(unittest.TestCase):
    def test_long_press_and_back_actions(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter(bbc_states=[('running', '', 42)], remaining=3)
            client = FakeClient([
                _decision('long_press', x=200, y=320, duration_ms=1100, reason='长按查看详情'),
                _decision('back', reason='按返回键关闭页面'),
                _decision('done', quest_status='in_progress', reason='继续运行'),
            ])
            ctx = recovery.RecoveryContext(mode='watch', event='stalled', quest_hint='sword7', expect_bbc_running=True)
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertTrue(res.recovered)
            self.assertEqual(
                adapter.calls,
                [('long_press', 200, 320, 1100, (2560, 1440)), ('back',)],
            )

    def test_restart_and_resume_flow(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter(bbc_states=[('running', '', 42)], remaining=7)
            client = FakeClient([
                _decision('stop_bbc', quest_status='unknown', reason='游戏卡死在助战页面'),
                _decision('restart_game', quest_status='unknown', reason='重启 FGO'),
                _decision('tap', x=640, y=500, quest_status='unknown', reason='点标题界面'),
                _decision('run_reenter', quest_status='visible', reason='重进原关卡'),
                _decision('resume_bbc', quest_status='ready_to_run', reason='启动 BBC 续跑'),
                _decision('done', quest_status='in_progress', reason='已恢复运行'),
            ])
            ctx = recovery.RecoveryContext(
                mode='chain',
                event='stalled',
                quest_hint='sword7',
                route_name='sword7',
                route_refs={'quest': []},
                expect_bbc_running=True,
            )
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertTrue(res.recovered)
            self.assertEqual(res.status, 'recovered')
            self.assertTrue(res.bbc_resumed)
            self.assertEqual(res.remaining_runs, 7)
            self.assertEqual(res.steps, 6)
            self.assertEqual(
                [c[0] for c in adapter.calls],
                ['stop_bbc', 'read_remaining_count', 'restart_game', 'tap', 'run_reenter', 'resume_bbc'],
            )
            self.assertEqual(adapter.calls[3], ('tap', 640, 500, (2560, 1440)))
            self.assertTrue((res.trace_dir / 'trace.jsonl').exists())
            self.assertTrue((res.trace_dir / 'step_01.png').exists())

    def test_inventory_full_sell_embers_flow(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter(
                bbc_states=[('halt', '所持有从者已满', 42)],
                remaining=15,
            )
            client = FakeClient([
                _decision('dismiss_bbc', reason='关闭停止弹窗'),
                _decision('tap', x=640, y=560, reason='点击前往灵基变还'),
                _decision('tap', x=900, y=140, reason='打开筛选并仅选经验值卡'),
                _decision('tap', x=1120, y=640, reason='确认变还种火'),
                _decision('run_reenter', quest_status='visible', reason='回到原关卡队伍确认页'),
                _decision('run_form', quest_status='ready_to_run', reason='复核编队'),
                _decision('resume_bbc', quest_status='ready_to_run', reason='重启 BBC'),
                _decision('done', quest_status='in_progress', reason='已恢复刷本'),
            ])
            ctx = recovery.RecoveryContext(
                mode='chain',
                event='halt',
                detail='所持有已满',
                quest_hint='tree-lv100',
                route_name='tree',
                route_refs={'quest': []},
                batch_path=Path(d) / '001.json',
                expect_bbc_running=True,
            )
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertTrue(res.recovered)
            self.assertEqual(res.remaining_runs, 15)
            self.assertIn(('run_form', str(Path(d) / '001.json')), adapter.calls)

    def test_quest_gone_forces_abort(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter()
            client = FakeClient([
                _decision('tap', x=500, y=300, quest_status='gone', reason='目标树已讨伐完毕'),
            ])
            ctx = recovery.RecoveryContext(mode='watch', event='halt', quest_hint='tree-a')
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertFalse(res.recovered)
            self.assertEqual(res.status, 'quest_gone')
            self.assertEqual(adapter.calls, [])

    def test_done_rejected_if_bbc_not_running(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter(bbc_states=[('idle', '', 42)], remaining=4)
            client = FakeClient([
                _decision('done', quest_status='ready_to_run', reason='误以为已开始'),
                _decision('resume_bbc', quest_status='ready_to_run', reason='补点启动 BBC'),
                _decision('done', quest_status='in_progress', reason='确认运行中'),
            ])
            ctx = recovery.RecoveryContext(mode='watch', event='unexpected_idle', expect_bbc_running=True)
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertTrue(res.recovered)
            self.assertEqual(res.steps, 3)
            self.assertIn('REJECTED', client.payloads[1][0]['last_action_result'])

    def test_step_and_time_limit_abort(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter()
            client = FakeClient([_decision('wait', seconds=2) for _ in range(3)])
            ctx = recovery.RecoveryContext(mode='watch', event='stalled', max_steps=2, max_seconds=100)
            res = recovery.RecoveryRunner(ctx, adapter=adapter, client=client, log_root=Path(d)).run()
            self.assertFalse(res.recovered)
            self.assertEqual(res.status, 'limit_exceeded')
            self.assertEqual(res.steps, 2)

            client2 = FakeClient([_decision('wait', seconds=2)])
            ctx2 = recovery.RecoveryContext(mode='watch', event='stalled', max_steps=10, max_seconds=5)
            res2 = recovery.RecoveryRunner(
                ctx2, adapter=adapter, client=client2, clock_fn=FakeClock(step=6.0), log_root=Path(d)
            ).run()
            self.assertFalse(res2.recovered)
            self.assertEqual(res2.status, 'limit_exceeded')

    def test_codex_client_resume_and_fallback(self):
        calls = []

        def fake_run(args, cwd, input, stdout, stderr, timeout, env, creationflags):
            calls.append(args)
            out_idx = args.index('-o') + 1
            out_file = Path(args[out_idx])
            if 'resume' in args and len(calls) == 2:
                out_file.write_text(json.dumps(_decision('wait', seconds=2)), encoding='utf-8')
                return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
            if 'resume' in args and len(calls) == 3:
                return SimpleNamespace(returncode=1, stdout=b'', stderr=b'resume error')
            out_file.write_text(json.dumps(_decision('done')), encoding='utf-8')
            line = json.dumps({'type': 'thread.started', 'thread_id': 'thr-123'}).encode('utf-8')
            return SimpleNamespace(returncode=0, stdout=line + b'\n', stderr=b'')

        with tempfile.TemporaryDirectory() as d, patch('recovery.subprocess.run', side_effect=fake_run):
            exe = Path(d) / 'codex.exe'
            exe.write_text('', encoding='utf-8')
            client = recovery.CodexRecoveryClient(model='gpt-6.3-astra', exe=exe)
            d1 = client.decide({'step': 1}, None, [])
            self.assertEqual(d1['action'], 'done')
            self.assertEqual(client.thread_id, 'thr-123')
            d2 = client.decide({'step': 2}, None, [])
            self.assertEqual(d2['action'], 'wait')
            self.assertIn('resume', calls[1])
            self.assertIn('thr-123', calls[1])
            d3 = client.decide({'step': 3}, None, [{'step': 1, 'action': 'done'}])
            self.assertEqual(d3['action'], 'done')
            self.assertIn('--ephemeral', calls[3])

    def test_bbc_wait_with_monitor(self):
        blank = Image.new('L', (84, 29), 255)
        with patch.object(bbc, 'bounded_check', return_value=('complete', 'ok', 42, {}, None)), \
             patch.object(bbc, 'report'), patch('time.sleep'):
            self.assertEqual(bbc.wait_with_monitor(42, 60), (0, 'complete', 'ok'))

        with patch.object(bbc, 'bounded_check', side_effect=[
            ('running', '', 42, {}, blank),
            ('running', '', 42, {}, blank),
        ]), patch('watch.capture', return_value=Image.new('RGB', (1280, 720), 'black')), \
             patch.object(bbc, 'report'), patch('time.sleep'), \
             patch('bbc.time.monotonic', side_effect=[0.0, 1.0, 2.0, 2.5, 3.0, 200.0, 200.0, 200.0]):
            rc, ev, _ = bbc.wait_with_monitor(42, 600, still_limit=180, progress_limit=600)
            self.assertEqual((rc, ev), (2, 'stalled'))

    def test_watch_recover_mode_integration(self):
        args = SimpleNamespace(
            hours=1, progress=600, still=180, image=True, local=False, retry=False,
            raid=False, recover=True, quest='剑冠Ⅶ', route=None, model='gpt-6.3-astra', max_recoveries=2,
        )
        ok_res = recovery.RecoveryResult(
            recovered=True, status='recovered', reason='重启恢复', next_step='继续',
            quest_status='in_progress', steps=4, bbc_resumed=True, remaining_runs=5, trace_dir=None,
        )
        with patch.object(watch.obs, 'observe', return_value=('alive', '', 42)), \
             patch.object(watch, 'bounded_check', side_effect=[
                 ('halt', '网络断开', 42, {}, None),
                 ('complete', 'ok', 42, {}, None),
             ]), \
             patch('bbc.lock', return_value=99), patch('bbc.state', return_value=('running', '', 42)), \
             patch.object(watch.obs.k, 'CloseHandle'), \
             patch('recovery.recover', return_value=ok_res) as rec, \
             patch('watch.time.sleep'):
            self.assertEqual(watch.monitor(args), 0)
            rec.assert_called_once()

    def test_chain_ai_recover_integration(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'input.csv'
            with path.open('w', encoding='utf-8', newline='') as f:
                out = csv.writer(f)
                out.writerow('起始局 结束局 位置 从者 从者ID 普通礼装 冠位礼装 战斗形象 茶壶'.split())
                for n in (1, 3):
                    for i in range(1, 7):
                        out.writerow([
                            n, n + 1, i,
                            '助战' if i == 2 else '红阎魔',
                            '' if i == 2 else '103700',
                            '检查报告 · 满破',
                            '迦勒底午茶时光 · 满破' if i == 1 else '',
                            '', '',
                        ])
            ok_res = recovery.RecoveryResult(
                recovered=True, status='recovered', reason='AI 已重进并继续', next_step='等待完成',
                quest_status='in_progress', steps=3, bbc_resumed=True, remaining_runs=2, trace_dir=None,
            )
            with patch.object(rotation.items, 'set_fire'), \
                 patch.object(rotation, 'BASE', Path(d)), \
                 patch.object(rotation.subprocess, 'run'), \
                 patch('bbc.lock'), \
                 patch('bbc.state', return_value=('idle', '', 42)), \
                 patch('bbc.wait_with_monitor', side_effect=[(2, 'stalled', ''), (0, 'complete', ''), (0, 'complete', '')]), \
                 patch('bbc.read_remaining_count', return_value=2), \
                 patch('observer.foreground', return_value=True), \
                 patch.object(route, 'load', return_value={}), \
                 patch.object(route, 'advance') as nav, \
                 patch('bbc.execute', return_value=0) as exe, \
                 patch('recovery.recover', return_value=ok_res) as rec, \
                 patch('builtins.input', return_value='CHAIN'), \
                 patch.object(sys, 'argv', [
                     'rotation', 'chain', '--csv', str(path), '--route', 'test',
                     '--batch', '1', '--through', '2', '--count', '2', '--ai-recover',
                 ]):
                rotation.main()
                nav.assert_called_once()
                rec.assert_called_once()
                self.assertEqual([c.args for c in exe.call_args_list], [('start', 2, 43200), ('dismiss',), ('start', 2, 43200)])
                history = next((Path(d) / 'plans').glob('*/history.jsonl')).read_text(encoding='utf-8')
                self.assertIn('ai_recover_start', history)
                self.assertIn('ai_recover_ok', history)


if __name__ == '__main__':
    unittest.main()
