"""Unit tests for BBC-Watch TCP transport against an in-process mock BBchannel TCP server."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import bbc
import burn
import flex
import items
import rotation
import watch


class MockBBCServer:
    """Minimal in-process BBchannel TCP server implementing the subset used by BBC-Watch."""

    def __init__(self):
        self.ready = True
        self.device_available = True
        self.device_running = False
        self.task_name = 'FGObattle'
        self.serialno = '127.0.0.1:16384'
        self.run_times = 5
        self.servant_slots = [True, True, True]
        self.start_status = ''
        self.start_error = ''
        self.start_dialogs: list[str] = []
        self.setting_on = False
        self.popups: list[dict] = []
        self.config: dict = {
            'server': 'CH',
            'assistIdx': 1,
            'servant_0_name': '红阎魔',
            'servant_1_name': '助战',
            'servant_2_name': '山南敬助',
            'round1_turns': 1,
            'round1_turn0_skill': [1, 4, [6, 1], [11, 1]],
            'round1_turn0_np': [1],
            'usedServant': [0, 2],
            'connectMode': 'ADB方式',
            'snapshotDevice': ['normal', '127.0.0.1:16384'],
            'operateDevice': ['normal', '127.0.0.1:16384'],
        }
        self.on_start = None
        self.loaded_configs: list[str] = []
        self.commands: list[tuple[str, dict]] = []
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(('127.0.0.1', 0))
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self.host, self.port = self._sock.getsockname()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(2)

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket):
        with conn:
            try:
                raw_len = conn.recv(4)
                if len(raw_len) < 4:
                    return
                size = struct.unpack('>I', raw_len)[0]
                buf = bytearray()
                while len(buf) < size:
                    chunk = conn.recv(size - len(buf))
                    if not chunk:
                        return
                    buf.extend(chunk)
                req = json.loads(buf.decode('utf-8'))
                cmd = req.get('cmd', '')
                args = req.get('args', {}) or {}
                resp = self._dispatch(cmd, args)
                out = json.dumps(resp, ensure_ascii=False).encode('utf-8')
                conn.sendall(struct.pack('>I', len(out)) + out)
            except Exception as exc:
                err = json.dumps({'success': False, 'error': str(exc)}, ensure_ascii=False).encode('utf-8')
                try:
                    conn.sendall(struct.pack('>I', len(err)) + err)
                except OSError:
                    pass

    def _dispatch(self, cmd: str, args: dict) -> dict:
        with self.lock:
            self.commands.append((cmd, dict(args)))
            if cmd == 'get_status':
                return {
                    'success': True,
                    'ready': self.ready,
                    'device_available': self.device_available,
                    'device_running': self.device_running,
                    'task_name': self.task_name,
                    'device_type': 'FGOdevice',
                    'device_info': {'serialno': self.serialno},
                    'battle_settings': {'run_times': self.run_times, 'apple_type': 'gold', 'battle_type_index': 0},
                    'popup_queue_size': len(self.popups),
                }
            if cmd == 'get_ui_status':
                return {
                    'success': True,
                    'device_running': self.device_running,
                    'battle_running': self.device_running and self.task_name == 'FGObattle',
                    'task_name': self.task_name,
                    'servant_slots': list(self.servant_slots),
                    'long_effect_on': False,
                    'setting_on': self.setting_on,
                    'start_status': self.start_status,
                    'start_error': self.start_error,
                    'start_dialogs': list(self.start_dialogs),
                }
            if cmd == 'get_popups':
                return {'success': True, 'popups': [dict(p) for p in self.popups]}
            if cmd == 'popup_response':
                pid = args.get('popup_id')
                before = len(self.popups)
                self.popups = [p for p in self.popups if p.get('id') != pid]
                if len(self.popups) == before:
                    return {'success': False, 'error': 'not found'}
                return {'success': True}
            if cmd == 'set_run_times':
                self.run_times = int(args['times'])
                return {'success': True, 'times': self.run_times}
            if cmd == 'connect_adb':
                self.device_available = True
                self.serialno = str(args['ip'])
                return {'success': True}
            if cmd == 'start_battle':
                if self.device_running:
                    return {'success': True, 'start_method': 'already_running'}
                self.start_status = 'dispatched'
                self.device_running = True
                cb = self.on_start
                if cb:
                    threading.Thread(target=cb, args=(self,), daemon=True).start()
                return {'success': True, 'start_method': 'direct_start_script', 'start_status': 'scheduled'}
            if cmd == 'stop_battle':
                self.device_running = False
                return {'success': True}
            if cmd == 'get_config':
                return {'success': True, 'config': json.loads(json.dumps(self.config))}
            if cmd == 'load_config':
                fn = str(args['filename'])
                self.loaded_configs.append(fn)
                data = json.loads(Path(fn).read_text(encoding='utf-8'))
                conn_keep = {k: self.config.get(k) for k in ('connectMode', 'snapshotDevice', 'operateDevice')}
                self.config = dict(data, **conn_keep)
                return {'success': True}
            return {'success': False, 'error': f'unknown {cmd}'}


class BbcTcpIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.srv = MockBBCServer()
        bbc.configure(mode='tcp', host=self.srv.host, port=self.srv.port)

    def tearDown(self):
        bbc.configure(mode='auto', host=None, port=None)
        bbc._CONFIG.update(mode=None, host=None, port=None)
        bbc._auto_gui_until = 0.0
        self.srv.close()

    def test_status_count_set_selftest_connect(self):
        with patch.object(bbc.o, 'SERIAL', '127.0.0.1:16384'):
            self.assertEqual(bbc.execute('status'), 0)
            self.assertEqual(bbc.execute('count'), 0)
            self.assertEqual(bbc.execute('selftest'), 0)
            self.assertEqual(self.srv.run_times, 5)
            self.assertEqual(bbc.execute('set', 3), 0)
            self.assertEqual(self.srv.run_times, 3)
            self.assertEqual(bbc.read_remaining_count(), 3)
            self.srv.device_available = False
            self.assertEqual(bbc.execute('connect'), 0)
            self.assertTrue(self.srv.device_available)

    def test_run_captures_auto_closing_complete_popup_and_dismiss(self):
        def lifecycle(srv: MockBBCServer):
            time.sleep(0.35)
            with srv.lock:
                srv.popups.append({
                    'id': 'p-complete',
                    'title': '脚本停止！',
                    'message': '页面0任务结束！\n已完成设定次数刷本任务！',
                    'type': 'showwarning',
                })
                srv.device_running = False
            # Simulate bbc_tcp_server auto-closing single-button popup after ~0.35s.
            time.sleep(0.35)
            with srv.lock:
                srv.popups.clear()

        self.srv.on_start = lifecycle
        with patch.object(bbc.o, 'foreground', return_value=True), \
             patch.object(bbc, '_json_read_shutdown_tcp', return_value=0), \
             patch.object(bbc.o, 'SERIAL', '127.0.0.1:16384'):
            self.assertEqual(bbc.execute('run', 2, 10), 0)
            # Popup already auto-closed -> dismiss succeeds cleanly.
            self.assertEqual(bbc.execute('dismiss'), 0)

    def test_dismiss_refuses_ask_dialog_and_running(self):
        self.srv.device_running = True
        with self.assertRaises(RuntimeError):
            bbc.execute('dismiss')
        self.srv.device_running = False
        self.srv.popups.append({'id': 'ask-1', 'title': '确认', 'message': '继续？', 'type': 'askyesno'})
        self.assertFalse(bbc.dismiss_stop_dialog(timeout=0.5))
        with self.assertRaises(RuntimeError):
            bbc.execute('dismiss')

    def test_stop_and_non_battle_guard(self):
        self.srv.device_running = True
        self.srv.task_name = 'other_task'
        with self.assertRaises(RuntimeError):
            bbc.execute('stop')
        self.srv.task_name = 'FGObattle'
        self.assertEqual(bbc.execute('stop'), 0)
        self.assertFalse(self.srv.device_running)

    def test_start_guards_and_mumu_serial(self):
        with patch.object(bbc.o, 'foreground', return_value=True), \
             patch.object(bbc, '_json_read_shutdown_tcp', return_value=0), \
             patch.object(bbc.o, 'SERIAL', '127.0.0.1:16384'):
            # Disconnected device
            self.srv.device_available = False
            with self.assertRaises(RuntimeError):
                bbc.execute('start', 1)
            self.srv.device_available = True
            # Mismatched ADB endpoint serial
            self.srv.serialno = '127.0.0.1:16385'
            with self.assertRaises(RuntimeError):
                bbc.execute('start', 1)
            # MuMu SDK JSON serial is accepted
            self.srv.serialno = '{"name": "MuMu模拟器12", "pkg": "com.bilibili.fatego"}'
            self.assertEqual(bbc.execute('start', 1), 0)
            self.srv.device_running = False
            # Empty front slot
            self.srv.servant_slots = [True, False, True]
            with self.assertRaises(RuntimeError):
                bbc.execute('start', 1)
            self.srv.servant_slots = [True, True, True]
            # FGO not foreground
            with patch.object(bbc.o, 'foreground', return_value=False):
                with self.assertRaises(RuntimeError):
                    bbc.execute('start', 1)

    def test_wait_with_monitor_complete_unexpected_idle_and_inventory(self):
        h = bbc.tcp_handle()

        def finish_ok(srv: MockBBCServer):
            time.sleep(0.2)
            with srv.lock:
                srv.popups.append({
                    'id': 'ok-1',
                    'title': '脚本停止！',
                    'message': '页面0任务结束！\n已完成设定次数脚本任务！',
                    'type': 'showinfo',
                })
                srv.device_running = False

        self.srv.device_running = True
        threading.Thread(target=finish_ok, args=(self.srv,), daemon=True).start()
        rc, ev, _ = bbc.wait_with_monitor(h, 5)
        self.assertEqual((rc, ev), (0, 'complete'))

        # Full inventory intercepted on halt/auto-close
        self.srv.popups.clear()
        self.srv.device_running = True
        blank = Image.new('RGB', (1280, 720), (0, 0, 0))
        with patch('watch.capture', return_value=blank), \
             patch('burn.overflow', return_value=True):
            rc, ev, _ = bbc.wait_with_monitor(h, 5, detect_full=True)
            self.assertEqual((rc, ev), (2, 'inventory'))

        # Unexpected idle without completion popup
        self.srv.popups.clear()
        self.srv.device_running = True
        threading.Thread(target=lambda: (time.sleep(0.15), setattr(self.srv, 'device_running', False)), daemon=True).start()
        rc, ev, _ = bbc.wait_with_monitor(h, 5)
        self.assertEqual((rc, ev), (2, 'unexpected_idle'))

    def test_batch_observe_integer_counter(self):
        b = watch.Batch()
        self.assertIsNone(b.observe('running', 'tcp://127.0.0.1:25001', 5, 0.0, 10.0))
        self.assertIsNone(b.observe('running', 'tcp://127.0.0.1:25001', 5, 9.0, 10.0))
        self.assertEqual(b.observe('running', 'tcp://127.0.0.1:25001', 5, 10.0, 10.0), 'no_progress')
        self.assertIsNone(b.observe('running', 'tcp://127.0.0.1:25001', 4, 11.0, 10.0))

    def test_flex_sync_over_tcp(self):
        with tempfile.TemporaryDirectory() as d:
            table = Path(d) / 'servant_info_CH.json'
            table.write_text(json.dumps({
                '红阎魔': {'SN': '103700'},
                '山南敬助': {'SN': '105500'},
                '齐格飞': {'SN': '100800'},
            }, ensure_ascii=False), encoding='utf-8')
            with patch.object(flex, 'find_servant_info_table', return_value=table):
                sync = flex.Sync(bbc, Path(d))
                new_page = dict(sync.original, servant_2_name='齐格飞')
                sync.apply(2, new_page)
                self.assertEqual(self.srv.config['servant_2_name'], '齐格飞')
                self.assertEqual(len(self.srv.loaded_configs), 1)
                self.assertEqual(sync.current['servant_2_name'], '齐格飞')

    def test_items_set_fire_tcp_behavior(self):
        # All zeros succeeds headless
        items.set_fire(bbc, {'ids': ['1', '', '3', '4', '5', '6']}, [0] * 6)
        # Non-zero raises clearly when no Win32 window
        with patch.object(bbc, 'win_handle', return_value=None):
            with self.assertRaises(RuntimeError):
                items.set_fire(bbc, {'ids': ['1', '', '3', '4', '5', '6']}, [1, 0, 0, 0, 0, 0])

    def test_burn_resume_allows_auto_closed_idle_in_tcp(self):
        h = bbc.tcp_handle()
        self.srv.device_running = False
        self.srv.popups.clear()
        self.srv.run_times = 2
        with patch.object(burn.o, 'frame', return_value=Image.new('RGB', (1280, 720))), \
             patch.object(burn, 'overflow', return_value=True), \
             patch.object(burn, 'clean') as clean, \
             patch('route.advance') as advance, \
             patch.object(burn.o, 'foreground', return_value=True), \
             patch.object(bbc, 'execute', return_value=0) as execute:
            self.assertEqual(burn.resume(h, {}, Mock(), Mock(), 3), 2)
            clean.assert_called_once()
            advance.assert_called_once()
            execute.assert_called_once_with('start', 2)

    def test_auto_fallback_and_strict_tcp_missing(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            closed_port = s.getsockname()[1]
        bbc.configure(mode='tcp', host='127.0.0.1', port=closed_port)
        self.assertEqual(bbc.state()[0], 'missing')
        bbc.configure(mode='auto', host='127.0.0.1', port=closed_port)
        with patch.object(bbc, 'bounded_check', return_value=('idle', '', 99, {}, None)):
            self.assertEqual(bbc.state(), ('idle', '', 99))

    def test_doctor_reports_tcp_probe(self):
        out = rotation.doctor(Path('data/example.csv'))
        self.assertIn(f'BBC TCP {self.srv.host}:{self.srv.port}: 可用', out)

    def test_wait_with_monitor_pause_after_battle(self):
        h = bbc.tcp_handle()
        # Case 1: armed at 5, drops to 4 -> stops BBC and returns user_paused
        self.srv.popups.clear()
        self.srv.device_running = True
        self.srv.run_times = 5
        def drop_to_4(srv: MockBBCServer):
            time.sleep(0.35)
            with srv.lock:
                srv.run_times = 4
        threading.Thread(target=drop_to_4, args=(self.srv,), daemon=True).start()
        rc, ev, body = bbc.wait_with_monitor(h, 5, pause_requested=lambda: True)
        self.assertEqual((rc, ev, body), (2, 'user_paused', '剩余 4 局'))
        self.assertFalse(self.srv.device_running)

        # Case 2: armed at 1, drops to 0 and finishes -> completes normally
        self.srv.popups.clear()
        self.srv.device_running = True
        self.srv.run_times = 1
        def finish_from_1(srv: MockBBCServer):
            time.sleep(0.25)
            with srv.lock:
                srv.run_times = 0
                srv.popups.append({
                    'id': 'ok-last',
                    'title': '脚本停止！',
                    'message': '页面0任务结束！\n已完成设定次数脚本任务！',
                    'type': 'showinfo',
                })
                srv.device_running = False
        threading.Thread(target=finish_from_1, args=(self.srv,), daemon=True).start()
        rc, ev, _ = bbc.wait_with_monitor(h, 5, pause_requested=lambda: True)
        self.assertEqual((rc, ev), (0, 'complete'))


if __name__ == '__main__':
    unittest.main()
