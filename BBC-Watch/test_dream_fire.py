import unittest
import numpy as np
import dream_fire as df


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, dt: float):
        self.now += dt


class FakeAdapter:
    def __init__(self, script, slot_match=True):
        self.script = list(script)
        self.idx = 0
        self.slot_match = slot_match
        self.actions = []
        self.clock = FakeClock()

    def _current(self):
        return self.script[min(self.idx, len(self.script) - 1)]

    def _step_on(self, event_name):
        if self.idx + 1 < len(self.script):
            self.idx += 1

    def shot(self):
        return self._current()['img']

    def ocr(self, image, roi):
        return self._current().get('ocr', {}).get(roi, [])

    def has_template(self, image, template, roi, threshold=0.75):
        return self._current().get('tpl', {}).get((template, roi))

    def click(self, x, y):
        self.actions.append(('click', x, y))
        handler = self._current().get('on_click')
        if handler:
            handler(self, x, y)
        else:
            self._step_on('click')

    def long_press(self, x, y, duration=0.95):
        self.actions.append(('long_press', x, y))
        self._step_on('long_press')

    def on_confirm_page(self):
        return bool(self._current().get('confirm_page', False))

    def verify_slot(self, slot, svt_id):
        return self.slot_match

    def slot_center(self, slot):
        return 134 + slot * 200, 298


def _blank(bgr=(30, 30, 30)):
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    img[:] = bgr
    return img


def _active_detail_img():
    img = _blank((30, 30, 30))
    # Bright blue button in ROI_DETAIL_UNLOCK_BTN (1040, 575, 200, 60)
    img[580:625, 1080:1200] = (140, 90, 40)
    return img


def _detail_frame(name='红阎魔', level=11, limit=11, active=True):
    return {
        'confirm_page': False,
        'img': _active_detail_img() if active else _blank((60, 60, 60)),
        'ocr': {
            df.ROI_CLOSE_DETAIL: [('关闭', 1.0, (5, 20, 68, 34))],
            df.ROI_TAB_STATUS: [('能力', 1.0, (540, 110, 83, 48))],
            df.ROI_DETAIL_NAME: [(name, 1.0, (1040, 5, 210, 60))],
            df.ROI_DETAIL_BOND: [
                ('牵绊等级', 1.0, (757, 474, 60, 19)),
                (f'{level}/{limit}', 0.99, (809, 441, 160, 68)),
            ],
            df.ROI_DETAIL_UNLOCK_BTN: [('牵绊上限开放', 1.0, (1083, 587, 115, 32))],
        },
    }


def _unlock_frame(name='红阎魔', level=11, owned=10, unlocked=False):
    ocr = {
        df.ROI_UNLOCK_TITLE: [('牵绊等级上限开放', 1.0, (817, 3, 456, 60))],
        df.ROI_UNLOCK_BACK: [('从者详情', 1.0, (62, 39, 90, 28)), ('返回至', 1.0, (70, 16, 72, 28))],
        df.ROI_UNLOCK_CARD_NAME: [(name, 1.0, (163, 618, 63, 24))],
        df.ROI_UNLOCK_OPEN_BTN: [('开放', 1.0, (1088, 640, 101, 59))],
        df.ROI_UNLOCK_ITEM: [
            ('所需', 1.0, (392, 538, 50, 27)),
            ('1', 1.0, (530, 539, 17, 23)),
            ('持有', 1.0, (393, 563, 48, 27)),
            (str(owned), 1.0, (510, 562, 41, 30)),
        ],
    }
    if unlocked:
        ocr[df.ROI_UNLOCK_FROM] = [(f'{level}/{level + 1}', 0.99, (435, 232, 144, 65))]
        ocr[df.ROI_UNLOCK_TO] = []
        ocr[df.ROI_UNLOCK_RIGHT_STATUS] = [('牵绊等级不足', 0.99, (850, 240, 180, 40))]
        ocr[df.ROI_UNLOCK_NOTICE] = [('未达到可以开放牵绊等级上限的牵绊等级', 0.99, (380, 120, 460, 40))]
    else:
        ocr[df.ROI_UNLOCK_FROM] = [(f'{level}/{level}', 0.99, (435, 232, 144, 65))]
        ocr[df.ROI_UNLOCK_TO] = [(f'{level}/{level + 1}', 0.99, (885, 232, 144, 62))]
    return {'confirm_page': False, 'img': _blank(), 'ocr': ocr}


def _modal_frame():
    return {
        'confirm_page': False,
        'img': _blank(),
        'ocr': {
            df.ROI_MODAL_BODY: [('是否进行牵绊等级上限开放？', 0.99, (435, 494, 396, 31))],
            df.ROI_MODAL_CANCEL: [('取消', 1.0, (398, 562, 89, 53))],
            df.ROI_MODAL_CONFIRM: [('决定', 0.95, (795, 563, 87, 52))],
        },
    }


def _result_banner_frame():
    return {
        'confirm_page': False,
        'img': _blank(),
        'ocr': {
            df.ROI_RESULT_BANNER: [('BOND LEVEL LIMIT OPEN', 0.99, (460, 220, 400, 40))],
            df.ROI_RESULT_PROMPT: [('请点击游戏界面', 0.99, (490, 620, 240, 40))],
        },
    }


def _confirm_frame():
    return {'confirm_page': True, 'img': _blank(), 'ocr': {}}


class DreamFireTests(unittest.TestCase):
    def test_pure_helpers(self):
        self.assertTrue(df.name_matches(['阿尔托莉雅·潘德拉贡〔Lily〕'], '阿尔托莉雅 潘德拉贡 [Lily]'))
        self.assertTrue(df.name_matches(['贝德维尔', 'e'], '贝德维尔'))
        self.assertFalse(df.name_matches(['梵高'], '红阎魔'))
        self.assertEqual(df.parse_bond_ratio(['牵绊等级', '11/11']), (11, 11))
        self.assertIsNone(df.parse_bond_ratio(['16/15']))
        self.assertIsNone(df.parse_bond_ratio(['12/11']))
        entries = [
            ('所需', (392, 538, 50, 27)),
            ('持有', (393, 563, 48, 27)),
            ('22', (510, 562, 41, 30)),
            ('1', (530, 539, 17, 23)),
        ]
        self.assertEqual(df.parse_lantern_counts(entries), (1, 22))
        self.assertTrue(df.is_unlock_button_active(_active_detail_img(), (1083, 587, 115, 32)))
        self.assertFalse(df.is_unlock_button_active(_blank((80, 80, 80)), (1083, 587, 115, 32)))
        self.assertEqual(df.classify_bond_state(11, 11, 11), 'need_feed')
        self.assertEqual(df.classify_bond_state(11, 12, 11), 'already_unlocked')
        self.assertEqual(df.classify_bond_state(10, 11, 11), 'mismatch')

    def test_happy_path_via_result_banner_and_unlock_back(self):
        script = [
            _confirm_frame(),
            _detail_frame('红阎魔', 11, 11),
            _unlock_frame('红阎魔', 11, owned=5, unlocked=False),
            _modal_frame(),
            _result_banner_frame(),
            _unlock_frame('红阎魔', 11, owned=4, unlocked=True),
            _detail_frame('红阎魔', 11, 12, active=False),
            _confirm_frame(),
        ]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, dry_run=False, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        res = runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 11}])
        self.assertEqual(res, [{'slot': 0, 'name': '红阎魔', 'status': 'fed', 'before': [11, 11], 'after': [11, 12]}])
        self.assertIn(('click', *df.SAFE_ADVANCE_TAP), adapter.actions)

    def test_happy_path_direct_to_detail_and_center_close(self):
        center_close = {
            'confirm_page': False,
            'img': _blank(),
            'ocr': {df.ROI_CENTER_CLOSE: [('关闭', 1.0, (590, 520, 100, 40))]},
        }
        script = [
            _confirm_frame(),
            _detail_frame('红阎魔', 12, 12),
            _unlock_frame('红阎魔', 12, owned=3, unlocked=False),
            _modal_frame(),
            center_close,
            _detail_frame('红阎魔', 12, 13, active=False),
            _confirm_frame(),
        ]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, dry_run=False, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        res = runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 12}])
        self.assertEqual(res[0]['status'], 'fed')
        self.assertEqual(res[0]['after'], [12, 13])

    def test_already_unlocked_skips_cleanly(self):
        script = [_confirm_frame(), _detail_frame('红阎魔', 12, 13), _confirm_frame()]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        res = runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 12}])
        self.assertEqual(res[0]['status'], 'already_unlocked')
        # Only long_press and <关闭 click
        self.assertEqual(len(adapter.actions), 2)

    def test_mismatch_fails_without_clicking(self):
        script = [_confirm_frame(), _detail_frame('红阎魔', 11, 12)]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        with self.assertRaises(RuntimeError):
            runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 12}])
        self.assertEqual(len(adapter.actions), 1)  # only long_press

    def test_dry_run_clicks_cancel_never_confirm(self):
        script = [
            _confirm_frame(),
            _detail_frame('贝德维尔', 11, 11),
            _unlock_frame('贝德维尔', 11, owned=22, unlocked=False),
            _modal_frame(),
            _unlock_frame('贝德维尔', 11, owned=22, unlocked=False),
            _detail_frame('贝德维尔', 11, 11),
            _confirm_frame(),
        ]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, dry_run=True, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        res = runner.run_targets([{'slot': 0, 'svt_id': '', 'name': '贝德维尔', 'level': 11}])
        self.assertEqual(res[0]['status'], 'dry_run_ok')
        # Verify cancel center (~442, 588) was clicked and confirm center (~838, 589) was NOT
        clicks = [a for a in adapter.actions if a[0] == 'click']
        self.assertTrue(any(390 <= x <= 490 and 550 <= y <= 620 for _, x, y in clicks))
        self.assertFalse(any(750 <= x <= 900 and 550 <= y <= 620 for _, x, y in clicks))

    def test_zero_lantern_aborts_before_open(self):
        script = [
            _confirm_frame(),
            _detail_frame('红阎魔', 11, 11),
            _unlock_frame('红阎魔', 11, owned=0, unlocked=False),
            _detail_frame('红阎魔', 11, 11),
            _confirm_frame(),
        ]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        with self.assertRaises(RuntimeError) as ctx:
            runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 11}])
        self.assertIn('库存不足', str(ctx.exception))
        clicks = [a for a in adapter.actions if a[0] == 'click']
        self.assertFalse(any(1050 <= x <= 1220 and 630 <= y <= 710 for _, x, y in clicks))

    def test_wrong_servant_name_fails_immediately(self):
        script = [_confirm_frame(), _detail_frame('梵高', 11, 11)]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        with self.assertRaises(RuntimeError):
            runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 11}])
        self.assertEqual(len(adapter.actions), 1)

    def test_post_feed_verification_failure_raises(self):
        script = [
            _confirm_frame(),
            _detail_frame('红阎魔', 12, 12),
            _unlock_frame('红阎魔', 12, owned=3, unlocked=False),
            _modal_frame(),
            _result_banner_frame(),
            _unlock_frame('红阎魔', 12, owned=3, unlocked=True),
            _detail_frame('红阎魔', 12, 12),
        ]
        adapter = FakeAdapter(script)
        runner = df.DreamFireRunner(adapter, sleep_fn=adapter.clock.advance, clock_fn=adapter.clock)
        with self.assertRaises(RuntimeError) as ctx:
            runner.run_targets([{'slot': 0, 'svt_id': '103700', 'name': '红阎魔', 'level': 12}])
        self.assertIn('复核失败', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
