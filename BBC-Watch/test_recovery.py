import csv
import json
import os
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


class EquipPositionTests(unittest.TestCase):
    def test_one_based_error_protects_other_slots(self):
        error = recovery.equip_error("普通礼装未通过复核：从左数第5位（从1开始），瓦尔基里")
        self.assertEqual(error['position_from_left'], 5)
        with patch.object(route, 'formation', return_value=True):
            recovery.guard_equip_slot(None, dict(x=944, y=474), error)
            with self.assertRaisesRegex(RuntimeError, '拦截第6位'):
                recovery.guard_equip_slot(None, dict(x=1150, y=473), error)
        with patch.object(route, 'formation', return_value=False):
            recovery.guard_equip_slot(None, dict(x=1150, y=473), error)
        self.assertIsNone(recovery.equip_error('其他错误 5'))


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
    def test_form_recovery_requires_verified_batch(self):
        verify = _decision('verify_form', quest_status='ready_to_run')
        done = _decision('done', quest_status='ready_to_run')
        for actions,expected in [([done],False),([verify,done],True),
                                 ([verify,_decision('tap',x=20,y=20),done],False)]:
            with self.subTest(actions=actions), tempfile.TemporaryDirectory() as d:
                adapter=FakeAdapter(on_confirm=True,bbc_states=[('idle','',42)])
                adapter.verify_form=lambda ctx: 'verified'
                ctx=recovery.RecoveryContext(mode='chain',event='form_failed',
                    detail='timeout',quest_hint='tree',expect_bbc_running=False,
                    batch_obj={'names':['target']})
                result=recovery.RecoveryRunner(ctx,adapter=adapter,
                    client=FakeClient(actions),log_root=Path(d)).run()
                self.assertEqual(result.recovered,expected,result.reason)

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
                ['stop_bbc', 'read_remaining_count', 'restart_game', 'tap', 'run_reenter', 'read_remaining_count', 'resume_bbc'],
            )
            self.assertEqual(adapter.calls[3], ('tap', 640, 500, (2560, 1440)))
            self.assertTrue((res.trace_dir / 'trace.jsonl').exists())
            self.assertTrue((res.trace_dir / 'step_01.png').exists())

    def test_halt_reenter_form_flow(self):
        with tempfile.TemporaryDirectory() as d:
            adapter = FakeAdapter(
                bbc_states=[('halt', '助战选择失败', 42)],
                remaining=15,
            )
            client = FakeClient([
                _decision('dismiss_bbc', reason='关闭停止弹窗'),
                _decision('run_reenter', quest_status='visible', reason='回到原关卡队伍确认页'),
                _decision('run_form', quest_status='ready_to_run', reason='复核编队'),
                _decision('resume_bbc', quest_status='ready_to_run', reason='重启 BBC'),
                _decision('done', quest_status='in_progress', reason='已恢复刷本'),
            ])
            ctx = recovery.RecoveryContext(
                mode='chain',
                event='halt',
                detail='助战选择失败',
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
            ctx = recovery.RecoveryContext(mode='watch', event='unexpected_idle', quest_hint='sword7', expect_bbc_running=True)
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

    def test_uncertain_count_does_not_restart(self):
        for count,upper in [(None,8),(9,8),(8,8)]:
            with tempfile.TemporaryDirectory() as d:
                a=FakeAdapter(bbc_states=[("idle","",42)],remaining=None)
                ctx=recovery.RecoveryContext(mode="chain",event="halt",quest_hint="A",remaining_runs=count,ceiling=upper)
                client=FakeClient([_decision("resume_bbc"),_decision("abort")])
                result=recovery.RecoveryRunner(ctx,adapter=a,client=client,log_root=Path(d)).run()
                self.assertFalse(result.recovered)
                self.assertNotIn("resume_bbc",[x[0] for x in a.calls])

    def test_stop_before_motion_and_unknown(self):
        for stop in (True,False):
            with tempfile.TemporaryDirectory() as d:
                a=FakeAdapter()
                client=FakeClient([_decision("tap",x=40,y=20) if stop else _decision("done",quest_status="unknown")])
                def check():
                    if stop and client.payloads: raise RuntimeError("cancel")
                ctx=recovery.RecoveryContext(mode="watch",event="stalled",quest_hint="A",check=check)
                result=recovery.RecoveryRunner(ctx,adapter=a,client=client,log_root=Path(d)).run()
                self.assertFalse(result.recovered)
                self.assertFalse(a.calls)

    def test_notes_are_specific_to_target_and_event(self):
        with tempfile.TemporaryDirectory() as d:
            for target,event,notes in [("A","halt",[]),("B","halt",[]),("A","stalled",[]),("A","halt",["map"])]:
                client=FakeClient([dict(_decision("done"),lesson="map")])
                ctx=recovery.RecoveryContext(mode="watch",event=event,quest_hint=target)
                result=recovery.RecoveryRunner(ctx,adapter=FakeAdapter(),client=client,log_root=Path(d)).run()
                self.assertTrue(result.recovered)
                self.assertEqual(client.payloads[0][0]["unverified_notes"],notes)

    def test_one_process_multiple_mcp_screenshots(self):
        import threading, base64
        import recovery_mcp
        import recovery_session
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as folder:
            pic=Path(folder)/"sample.png"
            Image.new("RGB",(128,72),"red").save(pic)
            session=recovery_session.CodexSession("codex","mock","test",lambda:None,20)
            proc=MagicMock(returncode=0)
            done=threading.Event()
            proc.poll.side_effect=lambda: 0 if done.is_set() else None
            replies=[]
            def task():
                try:
                    for act in ("observe","tap"):
                        msg=dict(method="tools/call",params=dict(name="game",
                            arguments=dict(action=act,x=45,y=12,reason="test",quest_status="visible")))
                        replies.append(recovery_mcp.dispatch(msg,session.listener.getsockname()[1],session.token))
                    session.output.write_text(json.dumps(dict(action="done",reason="ok")),encoding="utf8")
                finally:
                    done.set()
            with patch("recovery_session.subprocess.Popen",return_value=proc) as start:
                try:
                    session.start({},pic)
                    worker=threading.Thread(target=task,daemon=True)
                    worker.start()
                    for action in ("observe","tap","done"):
                        self.assertEqual(session.decide({},pic,[])["action"],action)
                    worker.join(2)
                    self.assertEqual(len(replies),2)
                    for response in replies:
                        self.assertEqual(base64.b64decode(response["content"][1]["data"]),pic.read_bytes())
                    start.assert_called_once()
                finally: session.close()

    def test_unlimited_recovery_budget(self):
        budget=recovery.Budget(None)
        for _ in range(120):
            budget.take(lambda _:None)
        self.assertEqual(budget.used,120)

    def test_session_permissions_and_budget(self):
        from recovery_session import CodexSession
        from unittest.mock import MagicMock
        budget=recovery.Budget(1)
        budget.take(print)
        with self.assertRaises(RuntimeError): budget.take(print)
        for full,mode in [(True,"danger-full-access"),(False,"read-only")]:
            session=CodexSession("codex","mock","test",lambda:None,30,full)
            with patch("recovery_session.subprocess.Popen",return_value=MagicMock()) as start:
                try:
                    session.start({},None)
                    args=start.call_args.args[0]
                    self.assertIn("--ephemeral",args)
                    self.assertEqual(args[args.index("--sandbox")+1],mode)
                    self.assertIn('approval_policy="never"',args)
                    self.assertIn('approval_mode="approve"',str(next(i for i in args if i.startswith("mcp_servers."))))
                finally: session.close()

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

    @patch("live_log._launch", new=lambda: (lambda data: None, lambda: None))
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
                 patch('bbc.read_remaining_count', return_value=2), patch('watch.capture',return_value=None), \
                 patch('observer.foreground', return_value=True), \
                 patch.object(route, 'load', return_value={}), \
                 patch.object(route,'return_to_support'),patch.object(route, 'advance') as nav, \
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

    def test_find_agy_exe_and_provider_defaults(self):
        self.assertEqual(recovery.normalize_provider(None), recovery.DEFAULT_PROVIDER)
        self.assertEqual(recovery.normalize_provider('agy'), 'agy')
        self.assertEqual(recovery.default_model('codex'), recovery.DEFAULT_MODEL)
        self.assertEqual(recovery.default_model('agy'), recovery.DEFAULT_AGY_MODEL)
        with self.assertRaises(ValueError):
            recovery.normalize_provider('invalid')
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / 'agy.exe'
            good.write_bytes(b'stub')
            bad = Path(d) / 'other.exe'
            bad.write_bytes(b'stub')
            with patch.dict(os.environ, {'BBC_AGY_EXE': str(good)}, clear=False):
                self.assertEqual(recovery.find_agy_exe(), good)
                self.assertEqual(recovery.find_ai_exe('agy'), good)
            with patch.dict(os.environ, {'BBC_AGY_EXE': str(bad)}, clear=False):
                with self.assertRaises(FileNotFoundError):
                    recovery.find_agy_exe()
            with patch.dict(os.environ, {'BBC_AGY_EXE': 'agy.exe'}, clear=False):
                with self.assertRaises(FileNotFoundError):
                    recovery.find_agy_exe()

    def test_agy_session_flags_isolation_and_output(self):
        import recovery_session
        from unittest.mock import MagicMock

        for full in (False, True):
            session = recovery_session.create_session('agy', 'agy.exe', 'gemini-4-hydrogen-medium', 'test', lambda: None, 30, full)
            proc = MagicMock(returncode=0)
            proc.poll.return_value = 0
            captured = {}

            def fake_popen(cmd, **kwargs):
                captured['cmd'] = cmd
                captured['cwd'] = Path(kwargs['cwd'])
                mcp_path = captured['cwd'] / '.agents' / 'mcp_config.json'
                captured['mcp'] = json.loads(mcp_path.read_text(encoding='utf8'))
                settings_path = Path(cmd[cmd.index('--settings') + 1])
                captured['settings'] = json.loads(settings_path.read_text(encoding='utf8'))
                kwargs['stdout'].write(json.dumps({
                    'status': 'SUCCESS',
                    'response': '',
                    'structured_output': {
                        'action': 'done',
                        'reason': '已恢复',
                        'quest_status': 'in_progress',
                        'next_step': '继续',
                        'lesson': '',
                    },
                }))
                kwargs['stdout'].flush()
                return proc

            with patch('recovery_session.subprocess.Popen', side_effect=fake_popen):
                try:
                    res = session.decide({'step': 1}, Path('dummy.png'), [])
                    self.assertEqual(res['action'], 'done')
                    self.assertEqual(res['screen_summary'], '已恢复')
                    cmd = captured['cmd']
                    self.assertIn('-p', cmd)
                    self.assertIn('observe', cmd[cmd.index('-p') + 1])
                    self.assertEqual(cmd[cmd.index('--output-format') + 1], 'json')
                    self.assertEqual(Path(cmd[cmd.index('--json-schema') + 1]).name, 'recovery-schema.json')
                    self.assertIn('--disable-slash-commands', cmd)
                    self.assertEqual(cmd[cmd.index('--model') + 1], 'gemini-4-hydrogen-medium')
                    if full:
                        self.assertIn('--dangerously-skip-permissions', cmd)
                        self.assertNotIn('--sandbox', cmd)
                    else:
                        self.assertIn('--sandbox', cmd)
                        self.assertNotIn('--dangerously-skip-permissions', cmd)
                        self.assertEqual(captured['settings']['toolPermission'], 'request-review')
                    self.assertEqual(captured['settings']['permissions']['allow'], ['mcp(bbc/game)'])
                    bbc_cfg = captured['mcp']['mcpServers']['bbc']
                    self.assertEqual(bbc_cfg['timeoutSeconds'], 360)
                    self.assertEqual(bbc_cfg['tools'], {'game': {'eager': True}})
                finally:
                    session.close()

    def test_agy_session_multiple_mcp_screenshots(self):
        import threading, base64
        import recovery_mcp
        import recovery_session
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as folder:
            pic = Path(folder) / 'sample.png'
            Image.new('RGB', (128, 72), 'blue').save(pic)
            session = recovery_session.AgySession('agy.exe', '', 'test', lambda: None, 20)
            proc = MagicMock(returncode=0)
            done = threading.Event()
            proc.poll.side_effect = lambda: 0 if done.is_set() else None
            replies = []

            def task():
                try:
                    for act in ('observe', 'tap'):
                        msg = dict(method='tools/call', params=dict(name='game',
                            arguments=dict(action=act, x=45, y=12, reason='test', quest_status='visible')))
                        replies.append(recovery_mcp.dispatch(msg, session.listener.getsockname()[1], session.token))
                    session.stdout_path.write_text(json.dumps({
                        'status': 'SUCCESS',
                        'response': json.dumps({
                            'action': 'done',
                            'reason': 'ok',
                            'quest_status': 'in_progress',
                            'next_step': '',
                            'lesson': '',
                        }),
                    }), encoding='utf8')
                finally:
                    done.set()

            with patch('recovery_session.subprocess.Popen', return_value=proc) as start:
                try:
                    session.start({}, pic)
                    self.assertNotIn('--model', start.call_args.args[0])
                    worker = threading.Thread(target=task, daemon=True)
                    worker.start()
                    for action in ('observe', 'tap', 'done'):
                        self.assertEqual(session.decide({}, pic, [])['action'], action)
                    worker.join(2)
                    self.assertEqual(len(replies), 2)
                    for response in replies:
                        self.assertEqual(base64.b64decode(response['content'][1]['data']), pic.read_bytes())
                    start.assert_called_once()
                finally:
                    session.close()

    def test_incident_diagnose_agy(self):
        import incident

        captured = {}

        def fake_run(args, **kwargs):
            captured['args'] = args
            settings_path = Path(args[args.index('--settings') + 1])
            captured['settings'] = json.loads(settings_path.read_text(encoding='utf8'))
            captured['has_image'] = (Path(kwargs['cwd']) / 'game.png').exists()
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({
                    'status': 'SUCCESS',
                    'structured_output': {
                        'action': 'hold',
                        'reason': '测试暂停',
                        'next_step': '人工检查',
                    },
                }).encode('utf-8'),
                stderr=b'',
            )

        with patch('recovery.find_agy_exe', return_value=Path('C:/agy/agy.exe')), \
             patch('incident.subprocess.run', side_effect=fake_run):
            img = Image.new('RGB', (16, 16), 'black')
            ans = incident.diagnose({'event': 'stalled'}, image=img, provider='agy', model='gemini-4-hydrogen-low')
            self.assertEqual(ans['action'], 'hold')
            self.assertTrue(captured['has_image'])
            self.assertEqual(captured['settings']['permissions']['allow'], ['read_file'])
            self.assertIn('--sandbox', captured['args'])
            self.assertEqual(captured['args'][captured['args'].index('--model') + 1], 'gemini-4-hydrogen-low')

        with patch('recovery.find_agy_exe', return_value=Path('C:/agy/agy.exe')), \
             patch('incident.subprocess.run', side_effect=fake_run):
            ans2 = incident.diagnose({'event': 'halt'}, image=None, provider='agy')
            self.assertEqual(ans2['reason'], '测试暂停')
            self.assertFalse(captured['has_image'])
            self.assertEqual(captured['settings'], {'toolPermission': 'strict'})
            self.assertNotIn('--model', captured['args'])


if __name__ == '__main__':
    unittest.main()
