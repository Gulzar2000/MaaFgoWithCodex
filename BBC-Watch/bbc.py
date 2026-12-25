"""Command interface for BBchannel (local TCP interface or Win32 desktop window)."""
import argparse, ctypes as c, json, os, re, subprocess, sys, time
from ctypes import wintypes as w
import _shared
import live_log

_shared.ensure()
from bbc_shared.adb_util import validate_local_endpoint
from bbc_shared.bbc_tcp import (
    BBCError,
    DEFAULT_HOST,
    DEFAULT_PORT,
    classify_popups, checked_popups, set_verified_count, run_times as _tcp_run_times,
    probe as tcp_probe,
    request as tcp_request,
)
import observer as o
from watch import bounded_check

u, k = o.u, o.k
u.GetClipboardData.restype = w.HANDLE
k.GlobalLock.restype = c.c_void_p
k.CreateMutexW.restype = w.HANDLE

VALID_MODES = ('auto', 'tcp', 'gui')
LOOPBACK_HOSTS = ('127.0.0.1', 'localhost', '::1')
_ADB_ENDPOINT_RE = re.compile(r'(?:127\.0\.0\.1|localhost):\d+')
_CONFIG = {'mode': None, 'host': None, 'port': None}
_auto_gui_until = 0.0
_SINGLE_BUTTON_POPUPS = ('showinfo', 'showwarning', 'showerror')
_TCP_POLL_INTERVAL = 0.3
_ADB_MONITOR_INTERVAL = 5.0


def configure(mode=None, host=None, port=None, *, export_env=False):
    global _auto_gui_until
    if mode is not None:
        mode = mode.strip().lower()
        if mode not in VALID_MODES:
            raise ValueError(f'BBC 模式无效：{mode}')
        _CONFIG['mode'] = mode
        if export_env:
            os.environ['BBC_MODE'] = mode
    if host is not None:
        host = host.strip()
        if not host:
            raise ValueError('BBC TCP 地址不能为空')
        _CONFIG['host'] = host
        if export_env:
            os.environ['BBC_TCP_HOST'] = host
    if port is not None:
        port = int(port)
        if not 1 <= port <= 65535:
            raise ValueError(f'BBC TCP 端口越界：{port}')
        _CONFIG['port'] = port
        if export_env:
            os.environ['BBC_TCP_PORT'] = str(port)
    _auto_gui_until = 0.0


def get_mode():
    mode = (_CONFIG['mode'] or os.environ.get('BBC_MODE', 'auto') or 'auto').strip().lower()
    if mode not in VALID_MODES:
        raise ValueError(f'BBC 模式无效：{mode}')
    return mode


def tcp_endpoint():
    host = (_CONFIG['host'] or os.environ.get('BBC_TCP_HOST') or DEFAULT_HOST).strip()
    raw_port = _CONFIG['port']
    if raw_port is None:
        raw_env = (os.environ.get('BBC_TCP_PORT') or '').strip()
        raw_port = int(raw_env) if raw_env else DEFAULT_PORT
    if not 1 <= int(raw_port) <= 65535:
        raise ValueError(f'BBC TCP 端口越界：{raw_port}')
    return host, int(raw_port)


def tcp_handle():
    host, port = tcp_endpoint()
    return f'tcp://{host}:{port}'


def is_tcp_handle(h):
    return isinstance(h, str) and h.startswith('tcp://')


def tcp_call(cmd, timeout=None, **args):
    host, port = tcp_endpoint()
    if timeout is None:
        timeout = 25.0 if cmd in ('connect_adb', 'connect_mumu') else 6.0
    return tcp_request(host, port, cmd, args, timeout=timeout)


def add_transport_args(parser):
    parser.add_argument('--tcp', action='store_true', help='强制使用 BBC 本地 TCP 接口')
    parser.add_argument('--bbc-mode', choices=list(VALID_MODES), default=None, help='BBC 通信模式：auto/tcp/gui')
    parser.add_argument('--bbc-host', type=str, default=None, help='BBC TCP 地址（默认 127.0.0.1）')
    parser.add_argument('--bbc-port', type=int, default=None, help='BBC TCP 端口（默认 25001）')


def apply_transport_args(args):
    mode = getattr(args, 'bbc_mode', None)
    use_tcp = bool(getattr(args, 'tcp', False))
    if use_tcp and mode == 'gui':
        raise ValueError('--tcp 不能与 --bbc-mode gui 同时使用')
    if use_tcp:
        mode = 'tcp'
    host = getattr(args, 'bbc_host', None)
    port = getattr(args, 'bbc_port', None)
    if any(v is not None for v in (mode, host, port)):
        configure(mode=mode, host=host, port=port, export_env=True)


def lock():
    k.SetLastError(0)
    h = k.CreateMutexW(None, False, r'Local\BBCWatchControl')
    if not h or k.GetLastError() == 183:
        raise RuntimeError('已有控制任务')
    return h


def win_handle():
    try:
        s, _, h = o.observe()
        return h if h and s not in ('missing', 'ambiguous') else None
    except Exception:
        return None


def _tcp_popups():
    return checked_popups(tcp_call)


def _tcp_snapshot(timeout=4.0):
    h = tcp_handle()
    status = tcp_call('get_status', timeout=timeout)
    if status.get('ready') is not True:
        return 'unknown', 'BBC 正在初始化', h, status, {}, []
    popups = _tcp_popups()
    ui = tcp_call('get_ui_status', timeout=timeout)
    ps, pb = classify_popups(popups)
    if ps:
        return ps, pb, h, status, ui, popups
    if status.get('device_running'):
        task = str(status.get('task_name', ''))
        if task and task != 'FGObattle':
            return 'halt', f'其他任务运行中 {task}', h, status, ui, popups
        return 'running', '', h, status, ui, popups
    if ui.get('start_dialogs'):
        return 'dialog', ' '.join(str(x) for x in ui['start_dialogs']), h, status, ui, popups
    if ui.get('setting_on'):
        return 'dialog', '正在编辑操作序列', h, status, ui, popups
    if ui.get('start_status') == 'scheduled':
        return 'unknown', '启动调度中', h, status, ui, popups
    return 'idle', '', h, status, ui, popups


def _check_tcp_device(status):
    if status.get('device_available') is not True:
        raise RuntimeError('BBC 未连接游戏设备，请先在 BBC 连接或执行 bbc.cmd connect')
    serial = str((status.get('device_info') or {}).get('serialno', '')).strip()
    if _ADB_ENDPOINT_RE.fullmatch(serial) and serial != o.SERIAL.strip():
        raise RuntimeError(f'BBC 设备序列号 {serial} 与指定 ADB {o.SERIAL} 不一致')


def _json_read_shutdown_tcp():
    h = win_handle()
    if h:
        return json_read_shutdown(h)
    host, _ = tcp_endpoint()
    cfg = o.ROOT / 'UIsettings.json'
    if host in LOOPBACK_HOSTS and cfg.is_file() and (o.EXE.parent / 'bbc_tcp_server.py').is_file():
        return int(json.loads(cfg.read_text(encoding='utf-8-sig'))['shutdown'])
    return 0


def _merge_popups(seen, popups):
    for p in popups:
        key = p.get('id')
        if key is None:
            key = (p.get('title', ''), p.get('message', ''), p.get('type', ''))
        seen[key] = p


def state():
    global _auto_gui_until
    mode = get_mode()
    if mode == 'gui':
        s, body, h, _, _ = bounded_check()
        return s, body, h
    if mode == 'tcp':
        try:
            s, body, h, _, _, _ = _tcp_snapshot()
            return s, body, h
        except TimeoutError as exc:
            return 'hung', str(exc), None
        except (OSError, BBCError) as exc:
            return 'missing', str(exc), None
    # auto mode: prefer local TCP if listening; fall back to GUI window.
    if time.monotonic() >= _auto_gui_until:
        try:
            s, body, h, _, _, _ = _tcp_snapshot(timeout=0.35)
            return s, body, h
        except (OSError, BBCError):
            pass
    s, body, h, _, _ = bounded_check()
    if h:
        try:
            exe = o.executable(o.pid(h))
            if exe and not (exe.parent / 'bbc_tcp_server.py').is_file():
                _auto_gui_until = time.monotonic() + 3.0
        except Exception:
            pass
    return s, body, h


def report(s, body, h, extra=None):
    panel=live_log.current()
    if panel and body:
        panel.show('BBC 提示',body,error=s not in ('complete','running','idle'))
    payload = dict(state=s, message=body, hwnd=h)
    if extra:
        payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False), flush=True)

def guard(h,expected):
    s,body,current=state()
    if current!=h or s!=expected: raise RuntimeError(f'预期 {expected}，实际 {s} {body}')
    if u.GetForegroundWindow()!=h: raise RuntimeError('BBC 不在前台，已中止')

def focus(h,s):
    if not h: raise RuntimeError('未找到唯一 BBC 窗口')
    if u.GetForegroundWindow()!=h:
        u.keybd_event(18,0,0,0);u.keybd_event(18,0,2,0)
        u.SetForegroundWindow(h)
        time.sleep(.35)
    guard(h,s)

def click(h,x,y,expected='idle'):
    guard(h,expected)
    rect=w.RECT()
    u.GetClientRect(h,c.byref(rect))
    pt=w.POINT(round(x*rect.right/800),round(y*rect.bottom/580))
    u.ClientToScreen(h,c.byref(pt))
    if u.GetAncestor(u.WindowFromPoint(pt),2)!=h: raise RuntimeError('窗口被遮挡')
    if not u.SetCursorPos(pt.x,pt.y): raise RuntimeError('鼠标定位失败')
    time.sleep(.08)
    actual=w.POINT()
    u.GetCursorPos(c.byref(actual))
    if (actual.x,actual.y)!=(pt.x,pt.y) or u.GetForegroundWindow()!=h: raise RuntimeError('焦点改变')
    u.mouse_event(2,0,0,0,0);u.mouse_event(4,0,0,0,0)
    time.sleep(.26)

def key(h,value,ctrl=False):
    if u.GetForegroundWindow()!=h: raise RuntimeError('焦点改变')
    if ctrl: u.keybd_event(17,0,0,0)
    try:
        u.keybd_event(value,0,0,0);u.keybd_event(value,0,2,0)
    finally:
        if ctrl: u.keybd_event(17,0,2,0)
    time.sleep(.09)

def field(h):
    def white():
        img=o.ImageGrab.grab(window=h).convert('RGB').resize((800,580))
        return sum(min(img.getpixel((x,y)))>230 for x in range(210,288,3) for y in range(299,323,3))>110
    if not white(): click(h,157,310)
    if not white(): raise RuntimeError('未识别到次数输入框')
    click(h,251,310)

def read(h):
    key(h,65,True)
    before=u.GetClipboardSequenceNumber()
    key(h,67,True)
    if before==u.GetClipboardSequenceNumber() or not u.OpenClipboard(None):
        raise RuntimeError('无法复核次数')
    try:
        data=w.HANDLE(u.GetClipboardData(13))
        ptr=k.GlobalLock(data)
        if not ptr: raise RuntimeError('没有次数文本')
        try: value=c.wstring_at(ptr)
        finally: k.GlobalUnlock(data)
    finally: u.CloseClipboard()
    if not value.removeprefix('-').isascii() or not value.removeprefix('-').isdigit() or len(value)>12:
        raise RuntimeError('次数无效')
    return value

def put(h,value):
    guard(h,'idle')
    key(h,65,True)
    for ch in value: key(h,189 if ch=='-' else ord(ch))
    if read(h)!=value: raise RuntimeError('次数回读不一致，禁止启动')
    key(h,39)

def _tcp_wait(h, timeout):
    end = time.monotonic() + timeout
    began = False
    halted_since = None
    idle_since = None
    seen = {}
    while time.monotonic() < end:
        try:
            s, b, cur, status, _, popups = _tcp_snapshot()
        except (OSError, BBCError) as exc:
            report('missing', str(exc), None)
            return 2
        if cur != h:
            report(s, b, cur)
            return 2
        _merge_popups(seen, popups)
        if any(str(p.get('type', '')).startswith('ask') for p in seen.values()):
            ps, pb = classify_popups(list(seen.values()))
            report(ps or 'dialog', pb or b, h)
            return 2
        now = time.monotonic()
        if status.get('device_running'):
            task = str(status.get('task_name', ''))
            if task and task != 'FGObattle':
                report('halt', f'其他任务运行中 {task}', h)
                return 2
            live_log.remaining(_tcp_run_times(status))
            began = True
            halted_since = None
            idle_since = None
        elif began:
            if halted_since is None:
                halted_since = now
            ps, pb = classify_popups(list(seen.values()))
            if (ps and now - halted_since >= 0.8) or now - halted_since >= 1.8:
                if ps:
                    report(ps, pb, h)
                    return 0 if ps == 'complete' else 2
                report('idle', '未收到 BBC 完成通知', h)
                return 2
        else:
            ps, pb = classify_popups(list(seen.values()))
            if ps:
                report(ps, pb, h)
                return 0 if ps == 'complete' else 2
            if idle_since is None:
                idle_since = now
            if now - idle_since >= 1.5:
                report(s, b, h)
                return 2
        time.sleep(0.25 if halted_since is not None else _TCP_POLL_INTERVAL)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')


def wait(h, timeout):
    if is_tcp_handle(h):
        return _tcp_wait(h, timeout)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s, b, current = state()
        if h != current or s != 'running':
            report(s, b, current)
            return 0 if h == current and s == 'complete' else 2
        time.sleep(2)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')


def _tcp_wait_with_monitor(h, timeout, still_limit=180, progress_limit=600, detect_full=False, on_count=None, pause_requested=None):
    from watch import Batch, capture
    batch = Batch()
    end = time.monotonic() + timeout
    seen = {}
    began = False
    halted_since = None
    last_adb = -10.0
    pause_armed_at = None
    while time.monotonic() < end:
        try:
            s, body, current, status, _, popups = _tcp_snapshot()
        except (OSError, BBCError) as exc:
            report('missing', str(exc), None)
            return 2, 'missing', str(exc)
        now = time.monotonic()
        _merge_popups(seen, popups)
        if current and current != h:
            report(s, body, current)
            return 2, 'replaced', body
        running = bool(status.get('device_running'))
        if any(str(p.get('type', '')).startswith('ask') for p in seen.values()):
            ps, pb = classify_popups(list(seen.values()))
            report(ps or 'dialog', pb or body, current)
            return 2, ps or 'dialog', pb or body
        counter = _tcp_run_times(status) if running else None
        if running:
            task = str(status.get('task_name', ''))
            if task and task != 'FGObattle':
                report('halt', f'其他任务运行中 {task}', current)
                return 2, 'halt', f'其他任务运行中 {task}'
            began = True
            halted_since = None
            live_log.remaining(counter)
            if on_count: on_count(counter)
            if pause_requested and pause_requested():
                if pause_armed_at is None and type(counter) is int:
                    pause_armed_at = counter
                elif pause_armed_at is not None and type(counter) is int and counter < pause_armed_at:
                    if counter > 0:
                        try:
                            tcp_call('stop_battle')
                        except (OSError, BBCError) as exc:
                            report('halt', f'请求暂停停止 BBC 失败: {exc}', current)
                            return 2, 'halt', str(exc)
                        stop_end = time.monotonic() + 10.0
                        while time.monotonic() < stop_end:
                            try:
                                _, _, _, st_after, _, p_after = _tcp_snapshot()
                            except (OSError, BBCError):
                                break
                            _tcp_dismiss_single_buttons(p_after)
                            if not st_after.get('device_running'):
                                break
                            time.sleep(0.3)
                        report('user_paused', f'剩余 {counter} 局', current)
                        return 2, 'user_paused', f'剩余 {counter} 局'
            else:
                pause_armed_at = None
            event = batch.observe('running', h, counter, now, progress_limit)
            im = None
            if now - last_adb >= _ADB_MONITOR_INTERVAL:
                last_adb = now
                im = capture()
                if detect_full:
                    import burn
                    if burn.overflow(im):
                        return 2, 'inventory', body
                if not event:
                    event = batch.game(im, time.monotonic(), still_limit)
            if event:
                report(s, body, current)
                return 2, event, body
        elif began:
            if halted_since is None:
                halted_since = now
            if detect_full:
                im = capture()
                import burn
                if burn.overflow(im):
                    return 2, 'inventory', body
            ps, pb = classify_popups(list(seen.values()))
            if (ps and now - halted_since >= 0.8) or now - halted_since >= 1.8:
                if ps == 'complete':
                    report('complete', pb, current)
                    return 0, 'complete', pb
                if ps:
                    report(ps, pb, current)
                    return 2, ps, pb
                report('unexpected_idle', '', current)
                return 2, 'unexpected_idle', ''
        else:
            if detect_full and s == 'halt':
                im = capture()
                import burn
                if burn.overflow(im):
                    return 2, 'inventory', body
            event = batch.observe(s, current, counter, now, progress_limit)
            if event:
                report(s, body, current)
                if event == 'complete' and current == h:
                    return 0, 'complete', body
                return 2, event, body
        time.sleep(0.25 if halted_since is not None else _TCP_POLL_INTERVAL)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')


def wait_with_monitor(h, timeout, still_limit=180, progress_limit=600, detect_full=False, on_count=None, pause_requested=None):
    if is_tcp_handle(h):
        return _tcp_wait_with_monitor(h, timeout, still_limit=still_limit, progress_limit=progress_limit, detect_full=detect_full, on_count=on_count, pause_requested=pause_requested)
    from watch import Batch, capture
    batch = Batch()
    end = time.monotonic() + timeout
    pause_armed_at = None
    while time.monotonic() < end:
        s, body, current, _, counter = bounded_check()
        now = time.monotonic()
        if s == 'running' and current == h:
            if pause_requested and pause_requested():
                if pause_armed_at is None and type(counter) is int:
                    pause_armed_at = counter
                elif pause_armed_at is not None and type(counter) is int and counter < pause_armed_at:
                    if counter > 0:
                        execute('stop')
                        stop_end = time.monotonic() + 10.0
                        while time.monotonic() < stop_end:
                            st_after, _, _ = state()
                            if st_after != 'running':
                                break
                            time.sleep(0.3)
                        dismiss_stop_dialog()
                        report('user_paused', f'剩余 {counter} 局', current)
                        return 2, 'user_paused', f'剩余 {counter} 局'
            else:
                pause_armed_at = None
        event = batch.observe(s, current, counter, now, progress_limit)
        if current and current != h and not event:
            event = 'replaced'
        im = capture() if s == 'running' or (detect_full and s == 'halt') else None
        if detect_full and current == h:
            import burn
            if burn.overflow(im):
                return 2, 'inventory', body
        if not event and s == 'running':
            event = batch.game(im, time.monotonic(), still_limit)
        if event:
            report(s, body, current)
            if event == 'complete' and current == h:
                return 0, 'complete', body
            return 2, event, body
        time.sleep(5)
    raise TimeoutError('等待超时，BBC 可能仍在运行，不要重复启动')


def _tcp_dismiss_single_buttons(popups):
    for p in popups:
        if str(p.get('type', '')) in _SINGLE_BUTTON_POPUPS and p.get('id') is not None:
            try:
                tcp_call('popup_response', popup_id=p['id'], action='ok')
            except (OSError, BBCError):
                pass


def dismiss_stop_dialog(timeout=8):
    s, _, h = state()
    if is_tcp_handle(h):
        if s == 'idle':
            return True
        if s == 'running':
            return False
        try:
            popups = _tcp_popups()
        except (OSError, BBCError):
            return False
        if any(str(p.get('type', '')).startswith('ask') for p in popups):
            return False
        _tcp_dismiss_single_buttons(popups)
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            time.sleep(0.3)
            try:
                cur_s, _, cur_h, _, _, _ = _tcp_snapshot()
            except (OSError, BBCError):
                return False
            if cur_h == h and cur_s == 'idle':
                return True
            if cur_h != h or cur_s == 'running':
                return False
        return False
    if s == 'idle':
        return True
    if s not in ('complete', 'halt', 'disconnected', 'dialog') or not h:
        return False
    for d in o.windows():
        if o.pid(d) != o.pid(h):
            continue
        name = o.title(d)
        cls = c.create_unicode_buffer(128)
        o.u.GetClassNameW(d, cls, 128)
        if name.startswith('脚本停止') or (s == 'dialog' and cls.value == '#32770'):
            u.PostMessageW(d, 16, 0, 0)
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                time.sleep(.3)
                status, _, current = state()
                if current == h and status == 'idle':
                    return True
                if current not in (None, h):
                    break
            break
    return False


def read_remaining_count(fallback=None):
    try:
        s, _, h = state()
        if is_tcp_handle(h):
            val = _tcp_run_times(tcp_call('get_status'))
            return val if val is not None and 1 <= val <= 999 else fallback
        if s != 'idle' or not h:
            return fallback
        focus(h, 'idle')
        field(h)
        val = int(read(h))
        return val if 1 <= val <= 999 else fallback
    except Exception:
        return fallback


def _tcp_status_extra(status):
    return {
        'transport': 'tcp',
        'device_available': bool(status.get('device_available')),
        'run_times': _tcp_run_times(status),
        'serialno': str((status.get('device_info') or {}).get('serialno', '')),
    }


def execute(action, count=None, timeout=43200, *, connect_mumu_path=None, connect_mumu_index=0):
    global _auto_gui_until
    if action == 'open':
        _auto_gui_until = 0.0
    s, b, h = state()
    if action == 'status':
        if is_tcp_handle(h):
            try:
                ts, tb, th, status, _, _ = _tcp_snapshot()
                report(ts, tb, th, extra=_tcp_status_extra(status))
                return int(ts in ('missing', 'ambiguous', 'hung', 'unknown'))
            except (OSError, BBCError) as exc:
                report('missing', str(exc), None, extra={'transport': 'tcp'})
                return 1
        report(s, b, h)
        return int(s in ('missing', 'ambiguous', 'hung', 'unknown'))
    if action == 'open':
        mode = get_mode()
        launch_tcp = mode == 'tcp' or (
            mode == 'auto' and s == 'missing' and (o.EXE.parent / 'bbc_tcp_server.py').is_file()
        )
        if is_tcp_handle(h):
            until = time.monotonic() + 10
            while s == 'unknown' and time.monotonic() < until:
                time.sleep(0.5)
                s, b, h = state()
            report(s, b, h, extra={'transport': 'tcp'})
            return 0 if s == 'idle' else 2
        if launch_tcp:
            host, _ = tcp_endpoint()
            if host not in LOOPBACK_HOSTS:
                raise RuntimeError('TCP 自动启动仅支持本机回环地址')
            if s == 'missing':
                subprocess.Popen([str(o.EXE)], cwd=o.ROOT)
            until = time.monotonic() + 40
            while time.monotonic() < until:
                try:
                    ts, tb, th, _, _, _ = _tcp_snapshot(timeout=1.0)
                    s, b, h = ts, tb, th
                    if s == 'idle':
                        break
                except (OSError, BBCError):
                    pass
                time.sleep(0.6)
            report(s, b, h, extra={'transport': 'tcp'})
            return 0 if s == 'idle' else 2
        if s == 'missing':
            subprocess.Popen([str(o.EXE)], cwd=o.ROOT)
            for _ in range(30):
                time.sleep(1)
                s, b, h = state()
                if s == 'idle':
                    break
        report(s, b, h)
        return 0 if s == 'idle' else 2
    if action == 'connect':
        if not is_tcp_handle(h):
            raise RuntimeError('connect 仅支持 TCP 模式')
        if s != 'idle':
            raise RuntimeError(f'预期 idle，实际 {s} {b}')
        if connect_mumu_path:
            tcp_call('connect_mumu', path=connect_mumu_path, index=connect_mumu_index, timeout=25.0)
        else:
            addr = validate_local_endpoint(o.SERIAL.strip())
            tcp_call('connect_adb', ip=addr, timeout=25.0)
        ts, tb, th, status, _, _ = _tcp_snapshot()
        if status.get('device_available') is not True:
            raise RuntimeError('BBC 连接后仍无可用设备')
        report(ts, tb, th, extra=_tcp_status_extra(status))
        return 0
    if action == 'wait':
        if not h:
            raise RuntimeError(s)
        return wait(h, timeout)
    if action == 'dismiss':
        if is_tcp_handle(h):
            ts, tb, th, status, _, popups = _tcp_snapshot()
            if status.get('device_running'):
                raise RuntimeError('BBC 仍在运行，无法关闭弹窗')
            if any(str(p.get('type', '')).startswith('ask') for p in popups):
                raise RuntimeError('存在交互弹窗，禁止自动关闭')
            if ts == 'complete':
                _tcp_dismiss_single_buttons(popups)
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    time.sleep(0.3)
                    cur_s, _, cur_h, _, _, _ = _tcp_snapshot()
                    if cur_h == th and cur_s == 'idle':
                        return 0
                    if cur_h != th or cur_s not in ('complete', 'unknown'):
                        break
                raise RuntimeError('未确认返回空闲')
            if ts == 'idle' and not popups:
                return 0
            raise RuntimeError('仅关闭已正常完成的弹窗')
        if s != 'complete':
            raise RuntimeError('仅关闭已正常完成的弹窗')
        for d in o.windows():
            if o.pid(d) == o.pid(h) and o.title(d).startswith('脚本停止') and o.classify(o.dialog_text(d)) == 'complete':
                u.PostMessageW(d, 16, 0, 0)
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    time.sleep(.3)
                    status, _, current = state()
                    if current == h and status == 'idle':
                        return 0
                    if current not in (None, h) or status not in ('complete', 'running', 'unknown'):
                        break
                break
        raise RuntimeError('未确认返回空闲')
    if action == 'stop':
        if is_tcp_handle(h):
            ts, tb, th, status, _, _ = _tcp_snapshot()
            if not status.get('device_running'):
                raise RuntimeError(f'BBC 未在运行，实际 {ts} {tb}')
            task = str(status.get('task_name', ''))
            if task and task != 'FGObattle':
                raise RuntimeError(f'BBC 正在执行其他任务 {task}，未执行停止')
            tcp_call('stop_battle')
            until = time.monotonic() + 8
            result = (ts, tb, th)
            while time.monotonic() < until:
                time.sleep(0.3)
                cs, cb, ch, cstatus, _, _ = _tcp_snapshot()
                result = (cs, cb, ch)
                if not cstatus.get('device_running'):
                    break
            report(*result, extra={'transport': 'tcp'})
            return 0 if result[0] in ('idle', 'halt', 'complete') else 2
        focus(h, 'running')
        click(h, 387, 515, 'running')
        time.sleep(1)
        result = state()
        report(*result)
        return 0 if result[0] in ('idle', 'halt', 'complete') else 2
    if action not in ('count', 'selftest') and (not count or not 1 <= count <= 999):
        raise ValueError('次数要求 1..999')
    if is_tcp_handle(h):
        ts, tb, th, status, ui, popups = _tcp_snapshot()
        if ts != 'idle':
            raise RuntimeError(f'预期 idle，实际 {ts} {tb}')
        old = _tcp_run_times(status)
        if old is None:
            raise RuntimeError('无法读取 BBC 次数')
        if action == 'count':
            print(old)
            return 0
        if action == 'selftest':
            target = 2 if old != 2 else 3
            try:
                tcp_call('set_run_times', times=target)
                got = _tcp_run_times(tcp_call('get_status'))
                if got != target:
                    raise RuntimeError(f'次数回读不一致：预期 {target}，实际 {got}')
            finally:
                tcp_call('set_run_times', times=old)
                restored = _tcp_run_times(tcp_call('get_status'))
                if restored != old:
                    raise RuntimeError(f'次数恢复不一致：预期 {old}，实际 {restored}')
            print('次数写入及恢复通过', old)
            return 0
        set_verified_count(tcp_call, count)
        print('count', count, flush=True)
        if action == 'set':
            return 0
        _check_tcp_device(status)
        if ui.get('servant_slots') != [True, True, True]:
            raise RuntimeError('BBC 前三位有空位，禁止启动')
        if not o.foreground():
            raise RuntimeError('指定模拟器未显示 FGO')
        if _json_read_shutdown_tcp():
            raise RuntimeError('BBC 配置启用了关机')
        if _tcp_popups():
            raise RuntimeError('BBC 存在未处理弹窗，禁止启动')
        r = tcp_call('start_battle')
        if r.get('start_method') == 'already_running':
            raise RuntimeError('BBC 已有战斗在运行，不接管')
        end = time.monotonic() + 15
        result = (ts, tb, th)
        while time.monotonic() < end:
            time.sleep(_TCP_POLL_INTERVAL)
            cs, cb, ch, _, cui, _ = _tcp_snapshot()
            result = (cs, cb, ch)
            if cs == 'running':
                break
            if cui.get('start_status') == 'failed':
                result = ('halt', str(cui.get('start_error') or '启动失败'), ch)
                break
            if cs in ('complete', 'halt', 'disconnected', 'dialog'):
                break
        report(*result, extra={'transport': 'tcp'})
        if result[0] != 'running' or result[2] != th:
            return 2
        return wait(th, timeout) if action == 'run' else 0
    focus(h, 'idle')
    field(h)
    old = read(h)
    if action == 'count':
        print(old)
        return 0
    if action == 'selftest':
        try:
            put(h, '2' if old != '2' else '3')
        finally:
            put(h, old)
        print('次数写入及恢复通过', old)
        return 0
    put(h, str(count))
    print('count', count, flush=True)
    if action == 'set':
        return 0
    if not o.foreground():
        raise RuntimeError('指定模拟器未显示 FGO')
    if json_read_shutdown(h):
        raise RuntimeError('BBC 配置启用了关机')
    if read(h) != str(count):
        raise RuntimeError('次数改变')
    click(h, 387, 515)
    end = time.monotonic() + 5
    while True:
        time.sleep(.3)
        result = state()
        if result[0] != 'idle' or result[2] != h or time.monotonic() >= end:
            break
    report(*result)
    if result[0] != 'running' or result[2] != h:
        return 2
    return wait(h, timeout) if action == 'run' else 0


def json_read_shutdown(h):
    exe = o.executable(o.pid(h))
    if exe not in (o.ORIGINAL, o.EXE):
        raise RuntimeError('BBC 实例发生变化')
    path = exe.parents[2] / 'UIsettings.json'
    return int(json.loads(path.read_text(encoding='utf-8-sig'))['shutdown'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices='open connect status count set start run wait dismiss stop selftest'.split())
    p.add_argument('count', type=int, nargs='?')
    p.add_argument('--timeout', type=int, default=43200)
    p.add_argument('--mumu-path', type=str, default=None, help='connect 时可选指定 MuMu 安装目录')
    p.add_argument('--mumu-index', type=int, default=0, help='connect 时可选指定 MuMu 实例序号')
    add_transport_args(p)
    a = p.parse_args()
    if a.timeout <= 0:
        p.error('timeout')
    apply_transport_args(a)
    if a.action not in ('status', 'wait', 'stop'):
        mutex = lock()
    if a.action=='run' and a.count:
        with live_log.window('BBC 刷本',a.count) as panel:
            panel.begin('单次任务',a.count,a.count)
            rc=execute(a.action,a.count,a.timeout)
            if rc==0: panel.complete()
            panel.finish(rc==0)
            return rc
    return execute(a.action, a.count, a.timeout, connect_mumu_path=a.mumu_path, connect_mumu_index=a.mumu_index)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
