"""Single-carry BBC profiles. No ADB, file writes or Windows imports."""
import re

CHOICES = ('support', '1', '2', '3')


def carry_slot(page, choice):
    """Return a one-based slot. A number explicitly means an owned servant."""
    idx = page.get('assistIdx')
    if type(idx) is not int or idx not in range(3) or choice not in CHOICES:
        raise ValueError('一人队需要一个前排助战和明确的主力位置')
    if choice == 'support':
        return idx + 1
    slot = int(choice)
    if slot == idx + 1:
        raise ValueError(f'第 {slot} 位是助战，请选择助战主力或其他自有位置')
    return slot


def validate_solo(page, choice):
    slot = carry_slot(page, choice)
    if choice == 'support' and page.get('assistMode') in EQUIPMENT_MODES:
        raise ValueError('助战主力需要指定从者，不能使用仅礼装模式')
    if page.get('server') != 'CH' or page.get('specialKeys') or not page.get('round1_turns'):
        raise ValueError('一人队仅支持国服普通周回策略')
    for i in range(3):
        name = page.get(f'servant_{i}_name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('请在 BBC 填满前排三人')
    skills = range(3 * slot - 2, 3 * slot + 1)
    for key, actions in page.items():
        if not key.startswith('round') or actions in (None, [], '', 0):
            continue
        if re.fullmatch(r'round[0-9]+_turns', key) and type(actions) is int and actions > 0:
            continue
        match = re.fullmatch(r'round[0-9]+(?:_turn[0-9]+)?_(skill|extraSkill|np)', key)
        if not match or not isinstance(actions, list):
            raise ValueError(f'{key} 含未知条件或高级操作，无法核实一人队')
        for action in actions:
            if match[1] == 'np':
                if type(action) is not int or action != slot:
                    raise ValueError(f'{key} 只允许第 {slot} 位主力使用宝具')
                continue
            parts = action if isinstance(action, list) else [action]
            if len(parts) not in (1, 2) or any(type(x) is not int for x in parts):
                raise ValueError(f'{key} 操作 {action} 疑似换人或未知技能')
            code = parts[0]
            if code in range(1, 10) and code not in skills:
                actor = (code - 1) // 3 + 1
                number = (code - 1) % 3 + 1
                raise ValueError(f'主力在第 {slot} 位，手法还使用了第 {actor} 位的技能 {number}。'
                                 f'请核对前排模式和 BBC 手法（{key}）。')
            if code not in range(1, 13) or (len(parts) == 2 and parts[1] != slot):
                raise ValueError(f'{key} 操作 {action} 指向非主力或含未知技能')
    return slot


def solo_page(page, by_id, ids, choice):
    """by_id maps canonical SN strings to all BBC names. ids use CSV order."""
    slot = validate_solo(page, choice)
    support = page['assistIdx']
    if len(ids) < 3 or ids[support] not in ('', None):
        raise ValueError('CSV 助战位置与 BBC 不一致')
    result = page.copy()
    for i in range(3):
        if i == support:
            continue
        sn = str(ids[i])
        if not re.fullmatch('[0-9]+', sn) or int(sn) < 1:
            raise ValueError(f'第 {i+1} 位必须有自有从者 ID')
        names = by_id.get(str(int(sn)), ())
        if len(names) != 1 or not isinstance(names[0], str) or not names[0].strip():
            raise ValueError(f'第 {i+1} 位 ID {sn} 无法在 BBC 国服索引中唯一匹配')
        key = f'servant_{i}_name'
        if i + 1 == slot:
            if page[key] != names[0]:
                raise ValueError(f'自有主力第 {slot} 位 ID {sn} 与 BBC 模板不符')
        else:
            result[key] = names[0]
    return result


EQUIPMENT_MODES = ('仅礼装', '冠位助战仅礼装')


def equipment_page(page, normal='', grand=''):
    """Owned carry only. The support name remains a BBC front-slot placeholder."""
    def parse(raw):
        raw = (raw or '').strip()
        if raw in ('', '-', '—', '无', '空', '无礼装', '未装备', '/', '不限', '无要求'):
            return '', False
        parts = re.fullmatch(r'(.+?)\s*[·•]\s*满破', raw)
        name = parts[1].strip() if parts else raw
        if name in ('其它五星','其他五星'):
            raise ValueError('仅礼装模式需要具体助战礼装名')
        return name, bool(parts)
    left, left_mlb = parse(normal)
    right, right_mlb = parse(grand)
    result = page.copy()
    if right:
        result.update(assistMode='冠位助战仅礼装',
                      assistEquip=[[left] if left else None, None, [right]])
    elif left:
        result.update(assistMode='仅礼装', assistEquip=[left, None, None])
    else:
        # Without a CSV requirement only reuse an explicit, nonempty CE filter.
        opts = page.get('assistEquip')
        if not isinstance(opts,list) or len(opts)!=3:
            raise ValueError('请在 CSV 或 BBC 中指定助战礼装')
        def named(x):
            return isinstance(x,str) and bool(x.strip())
        if page.get('assistMode') in ('冠位助战','冠位助战仅礼装'):
            if opts[1] or not any(opts) or not all(
                    x is None or (isinstance(x,list) and x and all(map(named,x))) for x in opts):
                raise ValueError('请指定可识别的冠位助战礼装')
            result['assistMode']='冠位助战仅礼装'
        elif any(map(named,opts)) and all(x is None or named(x) for x in opts):
            result['assistMode']='仅礼装'
        else:
            raise ValueError('请在 CSV 或 BBC 中指定助战礼装，不能无条件选人')
    if left_mlb or right_mlb:
        if left and right and left_mlb != right_mlb:
            raise ValueError('仅一个冠位子槽要求满破，暂不能可靠设置分槽满破')
        result['fullEquip'] = 1
    result.update(assistTags=[], onlyFriendAssist=0)
    return result
