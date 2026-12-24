"""CN 1280x720 inter-batch dream fire feeding and verification via MaaFramework."""
from __future__ import annotations

import re
import time

import numpy as np

BASE_W = 1280
BASE_H = 720

# Calibrated 1280x720 ROIs from CN MuMu screenshots and confirmed post-unlock screens.
ROI_CLOSE_DETAIL = (0, 0, 100, 80)
ROI_DETAIL_NAME = (514, 0, 766, 95)
ROI_TAB_STATUS = (490, 95, 185, 70)
ROI_DETAIL_BOND = (740, 435, 210, 110)
ROI_DETAIL_UNLOCK_BTN = (1040, 575, 200, 90)

ROI_UNLOCK_TITLE = (780, 0, 495, 85)
ROI_UNLOCK_BACK = (0, 0, 180, 82)
ROI_UNLOCK_NOTICE = (350, 110, 620, 70)
ROI_UNLOCK_CARD_NAME = (60, 605, 270, 50)
ROI_UNLOCK_FROM = (435, 225, 145, 75)
ROI_UNLOCK_TO = (885, 225, 145, 75)
ROI_UNLOCK_RIGHT_STATUS = (780, 220, 380, 85)
ROI_UNLOCK_ITEM = (385, 530, 175, 75)
ROI_UNLOCK_OPEN_BTN = (1020, 620, 255, 95)

ROI_MODAL_BODY = (200, 80, 880, 480)
ROI_MODAL_CANCEL = (260, 520, 300, 110)
ROI_MODAL_CONFIRM = (700, 520, 320, 110)

ROI_RESULT_PROMPT = (380, 580, 520, 130)
ROI_RESULT_BANNER = (430, 140, 720, 180)
ROI_CENTER_CLOSE = (450, 480, 380, 160)

SAFE_ADVANCE_TAP = (850, 200)

_RATIO_RE = re.compile(r'(\d{1,2})\s*/\s*(\d{1,2})')
_INT_RE = re.compile(r'\d+')


def normalize_name(text: str) -> str:
    if not text:
        return ''
    cleaned = text.strip().replace('\u3000', '')
    for ch in (' ', '\t', '\r', '\n', '·', '・', '•', '‧', '.', '-', '_'):
        cleaned = cleaned.replace(ch, '')
    trans = str.maketrans({'〔': '[', '〕': ']', '（': '(', '）': ')', '【': '[', '】': ']'})
    return cleaned.translate(trans).lower()


def name_matches(observed_texts, expected_name: str) -> bool:
    exp = normalize_name(expected_name)
    if not exp:
        return True
    texts = [t for t in observed_texts if t and t.strip()]
    if not texts:
        return False
    if any(normalize_name(t) == exp for t in texts):
        return True
    return normalize_name(''.join(texts)) == exp


def parse_bond_ratio(texts) -> tuple[int, int] | None:
    for text in texts:
        if not text:
            continue
        match = _RATIO_RE.search(text)
        if not match:
            continue
        level, limit = int(match[1]), int(match[2])
        if 0 <= level <= 15 and 5 <= limit <= 15 and level <= limit:
            return level, limit
    return None


def parse_lantern_counts(entries) -> tuple[int, int] | None:
    required = None
    owned = None
    req_cy = None
    own_cy = None
    nums = []
    for text, box in entries:
        if not text:
            continue
        compact = text.replace(' ', '')
        cy = box[1] + box[3] / 2.0
        if '所需' in compact:
            req_cy = cy
            m = _INT_RE.search(compact)
            if m:
                required = int(m[0])
        elif '持有' in compact:
            own_cy = cy
            m = _INT_RE.search(compact)
            if m:
                owned = int(m[0])
        elif compact.isdigit():
            nums.append((int(compact), cy))
    if required is None and req_cy is not None:
        candidates = [(abs(cy - req_cy), val) for val, cy in nums if abs(cy - req_cy) <= 18]
        if candidates:
            required = min(candidates)[1]
    if owned is None and own_cy is not None:
        candidates = [(abs(cy - own_cy), val) for val, cy in nums if abs(cy - own_cy) <= 18]
        if candidates:
            owned = min(candidates)[1]
    if required is None or owned is None:
        return None
    return required, owned


def is_unlock_button_active(image: np.ndarray, box) -> bool:
    if image is None or box is None:
        return False
    x, y, w, h = (int(v) for v in box)
    if w <= 0 or h <= 0:
        return False
    ih, iw = image.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(iw, x + w), min(ih, y + h)
    if x2 <= x1 or y2 <= y1:
        return False
    crop = image[y1:y2, x1:x2]
    blue_minus_red = float(crop[:, :, 0].mean()) - float(crop[:, :, 2].mean())
    return blue_minus_red >= 20.0


def classify_bond_state(level: int, limit: int, expected_level: int) -> str:
    if level == expected_level and limit == expected_level and 10 <= expected_level < 15:
        return 'need_feed'
    if level >= expected_level and limit >= expected_level + 1:
        return 'already_unlocked'
    return 'mismatch'


def _box_center(box) -> tuple[int, int]:
    return int(round(box[0] + box[2] / 2.0)), int(round(box[1] + box[3] / 2.0))


def _find_entry(entries, *keywords: str):
    for text, score, box in entries:
        compact = (text or '').replace(' ', '')
        if any(kw in compact for kw in keywords):
            return text, score, box
    return None


class MaaDreamFireAdapter:
    """Thin adapter binding MaaFramework context/controller & AutoFormationFromChaldea."""

    def __init__(self, formation_action, context):
        self.fa = formation_action
        self.context = context
        self.fa.context = context

    def shot(self) -> np.ndarray:
        img = self.fa._shot()
        if img is None:
            raise RuntimeError('未能读取模拟器画面')
        return img

    def _scale_roi(self, image: np.ndarray, roi: tuple[int, int, int, int]) -> list[int]:
        h, w = image.shape[:2]
        sx, sy = w / BASE_W, h / BASE_H
        x, y, rw, rh = roi
        return [
            int(round(x * sx)),
            int(round(y * sy)),
            int(round(rw * sx)),
            int(round(rh * sy)),
        ]

    def ocr(self, image: np.ndarray, roi: tuple[int, int, int, int]):
        scaled = self._scale_roi(image, roi)
        result = self.context.run_recognition(
            'bbc_watch_dream_ocr',
            image,
            {'bbc_watch_dream_ocr': {'recognition': {'type': 'OCR', 'param': {'roi': scaled}}}},
        )
        if not result or not result.hit:
            return []
        return [(r.text, float(r.score), tuple(r.box)) for r in (result.filtered_results or [])]

    def has_template(
        self,
        image: np.ndarray,
        template: str,
        roi: tuple[int, int, int, int],
        threshold: float = 0.75,
    ):
        scaled = self._scale_roi(image, roi)
        result = self.context.run_recognition(
            'bbc_watch_dream_tpl',
            image,
            {
                'bbc_watch_dream_tpl': {
                    'recognition': {
                        'type': 'TemplateMatch',
                        'param': {'template': template, 'roi': scaled, 'threshold': threshold},
                    }
                }
            },
        )
        if not result or not result.hit or not result.best_result:
            return None
        return tuple(result.best_result.box)

    def _scaled_point(self, x: int, y: int) -> tuple[int, int]:
        return int(round(x * self.fa.sx)), int(round(y * self.fa.sy))

    def click(self, x: int, y: int) -> None:
        px, py = self._scaled_point(x, y)
        self.fa.controller.post_click(px, py).wait()

    def long_press(self, x: int, y: int, duration: float = 0.95) -> None:
        if getattr(self.fa,'dream_serial',None):
            import observer as o
            from bbc_shared.viewport import infer_viewport_pil
            if o.SERIAL!=self.fa.dream_serial or not o.foreground() or not self.on_confirm_page():
                raise RuntimeError('梦火长按前设备或页面变化')
            px,py=infer_viewport_pil(o.frame()).map_point(x,y,1280,720)
            o.adb(f'shell:input swipe {px} {py} {px-1} {py+1} {max(1600,int(duration*1000))}')
            return
        px, py = self._scaled_point(x, y)
        self.fa.controller.post_touch_down(px, py, 0, 1).wait()
        try:
            time.sleep(duration)
        finally:
            self.fa.controller.post_touch_up(0).wait()

    def on_confirm_page(self) -> bool:
        return bool(self.fa._on_formation_confirm_page())

    def verify_slot(self, slot: int, svt_id: str) -> bool:
        if not svt_id:
            return True
        layout = self.fa._detect_slots_stable()
        if not layout or slot >= len(layout):
            return False
        return str(layout[slot].get('svt_id') or '') == str(svt_id)

    def slot_center(self, slot: int) -> tuple[int, int]:
        from formation_action import SLOT_ROIS

        x, y, w, h = SLOT_ROIS[slot]
        return int(round(x + w / 2.0)), int(round(y + h / 2.0))


class DreamFireRunner:
    """State machine for feeding and independently verifying Chaldea dream fire."""

    def __init__(self, adapter, dry_run: bool = False, sleep_fn=time.sleep, clock_fn=time.monotonic):
        self.adapter = adapter
        self.dry_run = dry_run
        self.sleep = sleep_fn
        self.clock = clock_fn

    def _to_base_point(self, image: np.ndarray, box) -> tuple[int, int]:
        cx, cy = _box_center(box)
        h, w = image.shape[:2]
        return int(round(cx * BASE_W / w)), int(round(cy * BASE_H / h))

    def _poll_until(self, timeout: float, check_fn, interval: float = 0.45):
        end = self.clock() + timeout
        while True:
            img = self.adapter.shot()
            value = check_fn(img)
            if value is not None:
                return img, value
            if self.clock() >= end:
                return None, None
            self.sleep(interval)

    def _wait_for_servant_detail(self, timeout: float = 8.0):
        def check(img):
            close_hit = _find_entry(self.adapter.ocr(img, ROI_CLOSE_DETAIL), '关闭')
            tab_hit = _find_entry(self.adapter.ocr(img, ROI_TAB_STATUS), '能力')
            if close_hit and tab_hit:
                back_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_BACK), '从者详情')
                if not back_hit:
                    return close_hit, tab_hit
            return None

        img, hits = self._poll_until(timeout, check)
        if hits is None:
            raise RuntimeError('未能打开从者详情页')
        close_hit, tab_hit = hits
        def bond_visible(frame):
            entries=self.adapter.ocr(frame, ROI_DETAIL_BOND)
            return _find_entry(entries,'牵绊等级') or parse_bond_ratio([e[0] for e in entries])
        if not bond_visible(img):
            self.adapter.click(*self._to_base_point(img, tab_hit[2]))
            img2, bond_hit = self._poll_until(
                4.0,
                bond_visible,
            )
            if bond_hit is None:
                raise RuntimeError('从者详情页未能切换到「能力」标签')
            img = img2
        return img, close_hit

    def _read_stable_bond(self, timeout: float = 6.0) -> tuple[np.ndarray, tuple[int, int]]:
        last = None
        end = self.clock() + timeout
        while True:
            img = self.adapter.shot()
            entries = self.adapter.ocr(img, ROI_DETAIL_BOND)
            ratio = parse_bond_ratio([t for t, _, _ in entries])
            if ratio is not None:
                if ratio == last:
                    return img, ratio
                last = ratio
            if self.clock() >= end:
                raise RuntimeError('未能稳定读取从者当前羁绊等级')
            self.sleep(0.35)

    def _verify_detail_name(self, img: np.ndarray, expected_name: str) -> None:
        if not expected_name:
            return
        entries = self.adapter.ocr(img, ROI_DETAIL_NAME)
        texts = [t for t, _, _ in entries]
        if not name_matches(texts, expected_name):
            raise RuntimeError(f'从者详情页名称不匹配：预期「{expected_name}」，实际 {texts}')

    def _close_detail_to_confirm(self, img: np.ndarray, close_hit) -> None:
        self.adapter.click(*self._to_base_point(img, close_hit[2]))
        end = self.clock() + 6.0
        while True:
            if self.adapter.on_confirm_page():
                return
            if self.clock() >= end:
                raise RuntimeError('关闭从者详情后未返回队伍确认页')
            self.sleep(0.4)

    def _wait_unlock_page(self, expected_name: str, expected_level: int, timeout: float = 8.0):
        def check(img):
            title_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_TITLE), '牵绊等级上限开放', '牵绊等级上限')
            back_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_BACK), '从者详情')
            open_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_OPEN_BTN), '开放')
            from_ratio = parse_bond_ratio([t for t, _, _ in self.adapter.ocr(img, ROI_UNLOCK_FROM)])
            to_ratio = parse_bond_ratio([t for t, _, _ in self.adapter.ocr(img, ROI_UNLOCK_TO)])
            item_entries = [(t, box) for t, _, box in self.adapter.ocr(img, ROI_UNLOCK_ITEM)]
            counts = parse_lantern_counts(item_entries)
            if not (title_hit and back_hit and open_hit and from_ratio and to_ratio and counts):
                return None
            return back_hit, open_hit, from_ratio, to_ratio, counts

        img, info = self._poll_until(timeout, check)
        if info is None:
            raise RuntimeError('未能完整识别「牵绊等级上限开放」页面')
        back_hit, open_hit, from_ratio, to_ratio, counts = info
        if from_ratio != (expected_level, expected_level) or to_ratio != (expected_level, expected_level + 1):
            raise RuntimeError(
                f'羁绊开放预览异常：实际 {from_ratio} -> {to_ratio}，预期 {(expected_level, expected_level)} -> {(expected_level, expected_level + 1)}'
            )
        if expected_name:
            card_texts = [t for t, _, _ in self.adapter.ocr(img, ROI_UNLOCK_CARD_NAME) if t and t.strip()]
            meaningful = [t for t in card_texts if len(normalize_name(t)) >= 2 or any('\u4e00' <= c <= '\u9fff' for c in t)]
            if meaningful and not name_matches(meaningful, expected_name):
                raise RuntimeError(f'开放页卡面从者名不匹配：预期「{expected_name}」，实际 {card_texts}')
        required, owned = counts
        if required != 1:
            raise RuntimeError(f'所需梦火数量异常：{required}')
        return img, back_hit, open_hit, owned

    def _wait_modal(self, timeout: float = 6.0):
        def check(img):
            body_hit = _find_entry(self.adapter.ocr(img, ROI_MODAL_BODY), '是否进行牵绊等级上限开放')
            cancel_hit = _find_entry(self.adapter.ocr(img, ROI_MODAL_CANCEL), '取消')
            confirm_hit = _find_entry(self.adapter.ocr(img, ROI_MODAL_CONFIRM), '决定')
            confirm_box = confirm_hit[2] if confirm_hit else self.adapter.has_template(img, '决定.png', ROI_MODAL_CONFIRM)
            if body_hit and cancel_hit and confirm_box is not None:
                return cancel_hit[2], confirm_box
            return None

        img, boxes = self._poll_until(timeout, check)
        if boxes is None:
            raise RuntimeError('未识别到「是否进行牵绊等级上限开放」确认弹窗')
        return img, boxes[0], boxes[1]

    def _wait_modal_closed(self, timeout: float = 8.0) -> None:
        end = self.clock() + timeout
        while True:
            img = self.adapter.shot()
            if not _find_entry(self.adapter.ocr(img, ROI_MODAL_BODY), '是否进行牵绊等级上限开放'):
                return
            if self.clock() >= end:
                raise RuntimeError('点击「决定」后确认弹窗未关闭')
            self.sleep(0.35)

    def _return_from_unlock_to_detail(self, img: np.ndarray, back_box) -> tuple[np.ndarray, tuple]:
        self.adapter.click(*self._to_base_point(img, back_box))
        return self._wait_for_servant_detail(timeout=6.0)

    def _advance_post_confirm_to_detail(self, expected_level: int, timeout: float = 40.0):
        modal_gone_at = self.clock()
        unlock_stuck_since = None
        end = self.clock() + timeout
        while self.clock() < end:
            img = self.adapter.shot()
            close_hit = _find_entry(self.adapter.ocr(img, ROI_CLOSE_DETAIL), '关闭')
            tab_hit = _find_entry(self.adapter.ocr(img, ROI_TAB_STATUS), '能力')
            back_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_BACK), '从者详情')
            if close_hit and tab_hit and not back_hit:
                return img, close_hit

            if _find_entry(self.adapter.ocr(img, ROI_MODAL_BODY), '是否进行牵绊等级上限开放'):
                raise RuntimeError('二次确认弹窗异常重现，禁止重复点击决定')

            prompt_hit = _find_entry(self.adapter.ocr(img, ROI_RESULT_PROMPT), '请点击游戏界面')
            banner_hit = _find_entry(self.adapter.ocr(img, ROI_RESULT_BANNER), 'BONDLEVELLIMITOPEN', 'BONDLIMIT')
            if prompt_hit or (banner_hit and not back_hit):
                unlock_stuck_since = None
                self.adapter.click(*SAFE_ADVANCE_TAP)
                self.sleep(1.0)
                continue

            title_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_TITLE), '牵绊等级上限开放', '牵绊等级上限')
            if back_hit and title_hit:
                from_ratio = parse_bond_ratio([t for t, _, _ in self.adapter.ocr(img, ROI_UNLOCK_FROM)])
                status_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_RIGHT_STATUS), '牵绊等级不足')
                notice_hit = _find_entry(self.adapter.ocr(img, ROI_UNLOCK_NOTICE), '未达到可以开放')
                if from_ratio == (expected_level, expected_level + 1) or status_hit or notice_hit:
                    self.adapter.click(*self._to_base_point(img, back_hit[2]))
                    self.sleep(1.0)
                    continue
                if unlock_stuck_since is None:
                    unlock_stuck_since = self.clock()
                if self.clock() - unlock_stuck_since >= 6.0:
                    self.adapter.click(*self._to_base_point(img, back_hit[2]))
                    self.sleep(1.0)
                    continue
                self.sleep(1.0)
                continue

            unlock_stuck_since = None
            center_close = _find_entry(self.adapter.ocr(img, ROI_CENTER_CLOSE), '关闭')
            if center_close:
                self.adapter.click(*self._to_base_point(img, center_close[2]))
                self.sleep(1.0)
                continue

            if self.clock() - modal_gone_at >= 1.5:
                self.adapter.click(*SAFE_ADVANCE_TAP)
            self.sleep(1.0)

        raise RuntimeError('喂梦火后未确认返回从者详情页，请人工检查现场')

    def run_targets(self, targets: list[dict]) -> list[dict]:
        if not self.adapter.on_confirm_page():
            raise RuntimeError('当前不在队伍确认页，禁止执行喂梦火')

        results = []
        for target in targets:
            slot = int(target['slot'])
            svt_id = str(target.get('svt_id') or '')
            name = str(target.get('name') or '')
            expected_level = int(target['level'])
            if not 0 <= slot < 6 or not 10 <= expected_level < 15:
                raise ValueError(f'梦火目标参数非法: {target}')
            if svt_id and not self.adapter.verify_slot(slot, svt_id):
                raise RuntimeError(f'槽位 {slot + 1} 从者与预期 {name}({svt_id}) 不一致')

            cx, cy = self.adapter.slot_center(slot)
            self.adapter.long_press(cx, cy)
            img, close_hit = self._wait_for_servant_detail(timeout=8.0)
            self._verify_detail_name(img, name)
            img, (cur_level, cur_limit) = self._read_stable_bond(timeout=6.0)

            state = classify_bond_state(cur_level, cur_limit, expected_level)
            if state == 'already_unlocked':
                print(
                    f'[WARN] {name or f"槽位{slot + 1}"} 当前羁绊已为 {cur_level}/{cur_limit}'
                    f'（可能已由 BBC 提前喂梦火或羁绊计算存在偏差），跳过重复喂梦火',
                    flush=True,
                )
                self._close_detail_to_confirm(img, close_hit)
                results.append(
                    {
                        'slot': slot,
                        'name': name,
                        'status': 'already_unlocked',
                        'before': [cur_level, cur_limit],
                        'after': [cur_level, cur_limit],
                    }
                )
                continue

            if state == 'mismatch':
                raise RuntimeError(
                    f'{name or f"槽位{slot + 1}"} 当前羁绊 {cur_level}/{cur_limit}，'
                    f'不符合预期 Lv.{expected_level}（羁绊计算可能异常），已保留详情现场并停止'
                )

            unlock_btn = _find_entry(self.adapter.ocr(img, ROI_DETAIL_UNLOCK_BTN), '牵绊上限开放', '牵绊上限')
            if not unlock_btn or not is_unlock_button_active(img, unlock_btn[2]):
                raise RuntimeError(f'{name or f"槽位{slot + 1}"} 的「牵绊上限开放」按钮不可用')
            self.adapter.click(*self._to_base_point(img, unlock_btn[2]))

            img, back_hit, open_hit, owned = self._wait_unlock_page(name, expected_level, timeout=8.0)
            if owned < 1:
                detail_img, detail_close = self._return_from_unlock_to_detail(img, back_hit[2])
                self._close_detail_to_confirm(detail_img, detail_close)
                raise RuntimeError(f'迦勒底之梦火库存不足（持有 {owned}，所需 1）')

            self.adapter.click(*self._to_base_point(img, open_hit[2]))
            modal_img, cancel_box, confirm_box = self._wait_modal(timeout=6.0)

            if self.dry_run:
                print(
                    f'[DRY-RUN] 校验通过，准备喂梦火：{name or f"槽位{slot + 1}"} '
                    f'{cur_level}/{cur_limit} -> {expected_level}/{expected_level + 1}，'
                    f'持有梦火 {owned}，点取消不消耗',
                    flush=True,
                )
                self.adapter.click(*self._to_base_point(modal_img, cancel_box))
                end = self.clock() + 6.0
                while _find_entry(self.adapter.ocr(self.adapter.shot(), ROI_MODAL_BODY), '是否进行牵绊等级上限开放'):
                    if self.clock() >= end:
                        raise RuntimeError('干跑点「取消」后弹窗未关闭')
                    self.sleep(0.35)
                img2, back_hit2, _, _ = self._wait_unlock_page(name, expected_level, timeout=6.0)
                detail_img, detail_close = self._return_from_unlock_to_detail(img2, back_hit2[2])
                self._close_detail_to_confirm(detail_img, detail_close)
                results.append(
                    {
                        'slot': slot,
                        'name': name,
                        'status': 'dry_run_ok',
                        'before': [cur_level, cur_limit],
                        'after': [cur_level, cur_limit],
                    }
                )
                continue

            self.adapter.click(*self._to_base_point(modal_img, confirm_box))
            self._wait_modal_closed(timeout=8.0)
            detail_img, detail_close = self._advance_post_confirm_to_detail(expected_level, timeout=40.0)
            detail_img, detail_close = self._wait_for_servant_detail(timeout=6.0)
            self._verify_detail_name(detail_img, name)
            detail_img, (new_level, new_limit) = self._read_stable_bond(timeout=6.0)
            if new_level != expected_level or new_limit != expected_level + 1:
                raise RuntimeError(
                    f'{name or f"槽位{slot + 1}"} 喂梦火复核失败：当前 {new_level}/{new_limit}，'
                    f'预期 {expected_level}/{expected_level + 1}'
                )
            self._close_detail_to_confirm(detail_img, detail_close)
            results.append(
                {
                    'slot': slot,
                    'name': name,
                    'status': 'fed',
                    'before': [cur_level, cur_limit],
                    'after': [new_level, new_limit],
                }
            )

        return results


def execute_via_maa(formation_action, res, tasker, targets: list[dict], dry_run: bool = False) -> list[dict]:
    from maa.custom_action import CustomAction

    outcome = {'results': None, 'error': None}

    class _DreamFireAction(CustomAction):
        def run(self, context, argv):
            try:
                adapter = MaaDreamFireAdapter(formation_action, context)
                outcome['results'] = DreamFireRunner(adapter, dry_run=dry_run).run_targets(targets)
                return CustomAction.RunResult(success=True)
            except Exception as exc:
                outcome['error'] = exc
                return CustomAction.RunResult(success=False)

    res.register_custom_action('bbc_watch_dream_fire', _DreamFireAction())
    node = 'bbc_watch_dream_fire_node'
    if not res.override_pipeline(
        {
            node: {
                'action': {'type': 'Custom', 'param': {'custom_action': 'bbc_watch_dream_fire'}},
                'next': [],
                'on_error': [],
            }
        }
    ):
        raise RuntimeError('无法注册梦火执行节点')
    job = tasker.post_task(node).wait()
    if outcome['error'] is not None:
        raise outcome['error']
    if outcome['results'] is None or not job.succeeded:
        raise RuntimeError('喂梦火任务执行失败')
    return outcome['results']
