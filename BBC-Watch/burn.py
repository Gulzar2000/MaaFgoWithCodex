"""CN 16:9 unlocked servant-tab burning. Only operate inside a positively identified overflow flow."""
from functools import lru_cache
from pathlib import Path
import json
import time
from PIL import Image, ImageChops, ImageStat
import observer as o
import _shared

_shared.ensure()
from bbc_shared.overflow import (
    OVERFLOW_BOXES,
    OVERFLOW_ENTER_TAP,
    is_overflow_pil,
    overflow_template_pil,
)
from bbc_shared.viewport import BlankFrame, normalize_pil

ROOT = Path(__file__).with_name('burn_ui')


BOX = json.loads((ROOT/'boxes.json').read_text())


class BurnError(RuntimeError):
    """Never fall back to AI or repeat a sale when the outcome is uncertain."""


def normalize(im):
    try:
        return normalize_pil(im, (1280, 720))[0]
    except BlankFrame:
        raise
    except ValueError as exc:
        raise BurnError('变还仅支持横屏有效 16:9 画面') from exc


@lru_cache(None)
def template(key):
    if key in OVERFLOW_BOXES:
        return overflow_template_pil(key)
    with Image.open(ROOT / (key + '.png')) as src:
        return src.convert('RGB')


def match(im, key, tolerance=7):
    if key == 'result_text':
        return match(im, 'done', tolerance) or match(im, 'qp_done', tolerance)
    delta = ImageChops.difference(im.crop(BOX[key]), template(key))
    return max(ImageStat.Stat(delta).mean) <= tolerance


def require(im, *keys):
    for key in keys:
        if not match(im, key):
            raise BurnError('变还页面复核失败 ' + key)


def frame():
    return normalize(o.frame())


def wait(*keys, seconds=8, alternate=()):
    end = time.monotonic() + seconds
    while True:
        try:
            im = frame()
        except BlankFrame:
            if time.monotonic() >= end:
                raise BurnError('变还等待期间画面持续纯色或黑屏')
            time.sleep(.35)
            continue
        if all(match(im, k) for k in keys):
            return im
        if alternate and all(match(im, k) for k in alternate):
            return im
        if time.monotonic() >= end:
            require(im, *keys)
        time.sleep(.35)

class Session:
    def __init__(self, h):
        self.h = h

    def guard(self):
        import bbc
        state, _, current = bbc.state()
        if not self.h or current != self.h or state != 'idle' or not o.foreground():
            raise BurnError('BBC 或游戏状态改变')

    def tap(self, x, y, *keys, delay=.65):
        self.guard()
        raw = o.frame()
        try:
            im, vp = normalize_pil(raw, (1280, 720))
        except (BlankFrame, ValueError) as exc:
            raise BurnError(str(exc)) from exc
        require(im, *keys)
        if not o.foreground():
            raise BurnError('FGO 已离开前台')
        px, py = vp.map_point(x, y, 1280, 720)
        o.adb(f'shell:input tap {px} {py}')
        time.sleep(delay)

    def select(self):
        self.guard()
        raw = o.frame()
        try:
            im, vp = normalize_pil(raw, (1280, 720))
        except (BlankFrame, ValueError) as exc:
            raise BurnError(str(exc)) from exc
        require(im, *LIST, 'plain', 'grey', 'disabled', 'top')
        # Android input swipe does not hold long enough. Release even if ADB fails.
        def motion(kind, x, y):
            px, py = vp.map_point(x, y, 1280, 720)
            return f'shell:input touchscreen motionevent {kind} {px} {py}'
        try:
            o.adb(motion('DOWN', 136, 248))
            time.sleep(.65)
            o.adb(motion('MOVE', 964, 248))
            time.sleep(.25)
            o.adb(motion('MOVE', 964, 700))
            for _ in range(14):
                time.sleep(1.5)
                if match(frame(), 'bottom'):
                    break
        finally:
            o.adb(motion('UP', 964, 700))
        time.sleep(.8)
        wait(*SELECTED, seconds=3)

    def run(self, record):
        wait('full', 'enter')
        record('burn_start', None)
        self.tap(*OVERFLOW_ENTER_TAP, 'full', 'enter')
        im = wait(*LIST, 'grey', 'disabled', seconds=30)
        if match(im, 'active'):
            self.tap(981, 128, *LIST, 'active', 'grey')
            wait('filter', 'reset', 'apply')
            self.tap(222, 634, 'filter', 'reset', 'apply', delay=1)
            self.tap(1052, 634, 'filter', 'reset', 'apply')
        wait(*LIST, 'plain', 'grey', 'disabled', 'top')
        self.select()
        self.tap(1154, 672, *SELECTED)
        wait(*CONFIRM)
        record('burn_pending', None)
        self.tap(840, 628, *CONFIRM)
        self.wait_result()
        record('burn_complete', None)
        self.tap(640, 628, *RESULT)
        wait(*LIST, 'grey', 'disabled', seconds=20)
        self.tap(99, 42, *LIST, 'grey', 'disabled')
        wait('workshop', 'link', 'close', seconds=20)
        self.tap(99, 42, 'workshop', 'link', 'close', delay=2)

    def wait_result(self):
        im = wait(*RESULT, seconds=35, alternate=QP_LIMIT)
        if not all(match(im, key) for key in RESULT):
            self.tap(927, 560, *QP_LIMIT)
            wait(*RESULT, seconds=35)


LIST = ('shop', 'tab', 'mode', 'grid', 'close')
SELECTED = (*LIST, 'plain', 'red', 'decide', 'bottom')
CONFIRM = ('confirm', 'prompt', 'sell', 'question', 'dimtab')
RESULT = ('confirm', 'result_text', 'ok')
QP_LIMIT = ('confirm', 'dimtab', 'qp_limit', 'qp_warning', 'qp_ok')


def overflow(im):
    return is_overflow_pil(im)


def blocked(im):
    try:
        im = normalize(im)
    except (BlankFrame, ValueError, BurnError):
        return False
    return any(match(im, k) for k in ('full', 'shop', 'confirm'))


def clean(h, record):
    try:
        Session(h).run(record)
    except Exception as exc:
        raise BurnError(f'变还已停止，不自动重试或交给 AI：{exc}') from exc


def resume(h, refs, budget, record, limit=None, verify=None):
    import bbc, route
    state, _, current = bbc.state()
    is_tcp = isinstance(h, str) and h.startswith('tcp://')
    allowed_states = ('running', 'halt', 'idle') if is_tcp else ('running', 'halt')
    if not h or current != h or state not in allowed_states or not overflow(o.frame()):
        raise BurnError('满仓或 BBC 状态已改变')
    if state == 'running':
        bbc.execute('stop')
    if state != 'idle' and not bbc.dismiss_stop_dialog():
        raise BurnError('未确认 BBC 已停')
    remaining = bbc.read_remaining_count()
    if not remaining or (limit is not None and remaining >= limit):
        raise BurnError('无法确认剩余次数已扣减，不重跑')
    record('burn_remaining', remaining)
    clean(h, record)
    route.advance(refs, budget, record, start='quest')
    if verify:
        verify()
    Session(h).guard()
    if bbc.execute('start', remaining) != 0:
        raise BurnError('变还后 BBC 未正常启动')
    record('burn_resumed', remaining)
    return remaining
