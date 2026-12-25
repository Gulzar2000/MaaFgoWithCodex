"""BBC 3.95 single-page strategy synchronization for a passive third slot."""
import ctypes as c
import hashlib
import json
import time
from pathlib import Path
import _shared

_shared.ensure()
from bbc_shared.bbc_profile import (
    THIRD_SLOT_KEY,
    index_servants_by_sn,
    read_single_page,
    resolve_passive_third,
    validate_passive_third,
)
from bbc_shared.paths import find_servant_info_table
from bbc_shared.planner import is_manual_normal_equip

BUILD = '9ae07a667eb3705a5775bef56c50f9d476aeb5ea5d856022d787d5ff7b20f102'
THIRD = THIRD_SLOT_KEY
_CONN_KEYS = ('connectMode', 'snapshotDevice', 'operateDevice')
validate = validate_passive_third
read_page = read_single_page


def _strip_conn(page):
    return {k: v for k, v in page.items() if k not in _CONN_KEYS}


def profiles(page, servants, batches, *, raid=False):
    validate(page)
    by_sn = index_servants_by_sn(servants)
    result = []
    for batch in batches:
        ids = batch['ids']
        if (not raid and batch['team']['onFieldSvts'][2]['grandSvt']) or any(
                row[0]=='3' and (is_manual_normal_equip(row[2]) or (row[4] and not raid)) for row in batch['manual']):
            raise ValueError('第三位需为普通自有从者，不可带手动礼装或形象要求')
        name = resolve_passive_third(page, by_sn, ids[:3])
        result.append(dict(page, servant_2_name=name))
    return result


def open_file(bbc, h, path):
    o = bbc.o
    u = o.u
    bbc.focus(h, 'idle')
    u.GetMenu.restype = u.GetSubMenu.restype = c.c_void_p
    menu = c.c_void_p(u.GetMenu(h))
    sub = c.c_void_p(u.GetSubMenu(menu, 0))
    if (u.GetMenuItemCount(menu), u.GetMenuItemCount(sub), u.GetMenuItemID(sub,0)) != (11,3,8):
        raise RuntimeError('BBC 菜单结构不匹配')
    if not u.PostMessageW(h, 0x111, 8, 0):
        raise RuntimeError('打开队伍配置失败')
    end = time.monotonic()+6
    while time.monotonic()<end:
        time.sleep(.15)
        dialog = u.GetForegroundWindow()
        if o.pid(dialog)!=o.pid(h) or o.title(dialog)!='选择要打开的配置文件':
            continue
        edits = []
        for child in o.windows(dialog):
            cls = c.create_unicode_buffer(100)
            u.GetClassNameW(child, cls, 100)
            if cls.value=='Edit' and u.GetDlgCtrlID(child)==1148 and u.IsWindowVisible(child):
                edits.append(child)
        if len(edits)!=1:
            continue
        value = str(path.resolve())
        buf = c.create_unicode_buffer(len(value)+2)
        if not u.SendMessageTimeoutW(edits[0],12,0,value,2,1000,c.byref(c.c_size_t())):
            break
        u.SendMessageTimeoutW(edits[0],13,len(buf),buf,2,1000,c.byref(c.c_size_t()))
        if buf.value!=value or u.GetForegroundWindow()!=dialog:
            break
        if u.PostMessageW(dialog,0x111,1,0):
            return
        break
    raise RuntimeError('BBC 打开配置对话框未通过复核')


class Sync:
    def __init__(self, bbc, directory, *, attach=False):
        self.bbc = bbc
        state, _, self.h = bbc.state()
        if state!='idle' and not (attach and state=='running' and bbc.is_tcp_handle(self.h)):
            raise RuntimeError('需要 BBC 空闲或正在接管 TCP 战斗')
        o = bbc.o
        self.tcp = isinstance(self.h, str) and self.h.startswith('tcp://')
        if self.tcp:
            cfg = bbc.tcp_call('get_config').get('config')
            if not isinstance(cfg, dict):
                raise RuntimeError('BBC TCP get_config 返回异常')
            table = find_servant_info_table([
                o.ROOT,
                o.ORIGINAL.parents[2],
                Path(__file__).resolve().parents[1] / 'BBchannel',
            ])
            self.settings = None
            self.servants = json.loads(table.read_text(encoding='utf-8-sig'))
            self.original = self.current = cfg
            self.directory = directory/'profiles'/str(time.time_ns())
            self.directory.mkdir(parents=True)
            self.write('original', self.original)
            return
        exe = o.executable(o.pid(self.h))
        if exe not in (o.EXE,o.ORIGINAL) or hashlib.sha256(exe.read_bytes()).hexdigest()!=BUILD:
            raise RuntimeError('自由第三位仅验证过 BBC 3.95.20261122 64 位')
        root = exe.parents[2]
        self.settings = root/'scripts_settings.json'
        self.servants = json.loads((root/'servant_info_CH.json').read_text(encoding='utf-8-sig'))
        self.original = self.current = read_page(self.settings)
        self.directory = directory/'profiles'/str(time.time_ns())
        self.directory.mkdir(parents=True)
        self.write('original',self.original)

    def write(self, label, page):
        path = self.directory/f'{label}.json'
        path.write_text(json.dumps(page,ensure_ascii=False,indent=2),encoding='utf8')
        return path

    def apply(self, label, page):
        if self.tcp:
            saved = self.bbc.tcp_call('get_config').get('config')
            if not isinstance(saved, dict):
                raise RuntimeError('BBC TCP get_config 返回异常')
            used = list(self.current.get('usedServant', []))
            used.extend(i for i in range(3) if i not in used)
            saved_cmp = _strip_conn(saved)
            cur_cmp = _strip_conn(self.current)
            if saved_cmp!=cur_cmp and saved_cmp!=dict(cur_cmp, usedServant=used):
                raise RuntimeError('BBC 配置中途变化，停止导入')
            st, _, h = self.bbc.state()
            if st!='idle' or h!=self.h:
                raise RuntimeError('BBC 窗口变化或未空闲')
            if _strip_conn(page)==cur_cmp:
                return
            path = self.write(label, page)
            self.bbc.tcp_call('load_config', filename=str(path.resolve()))
            verify = self.bbc.tcp_call('get_config').get('config')
            if (not isinstance(verify, dict)
                    or verify.get(THIRD)!=page[THIRD]
                    or _strip_conn(verify)!=_strip_conn(page)):
                raise RuntimeError(f'BBC 策略回读不一致，停止启动。备份目录 {self.directory}')
            st, _, h = self.bbc.state()
            if st!='idle' or h!=self.h:
                raise RuntimeError('BBC 配置载入后未处于空闲')
            self.current = verify
            print('BBC 已回读第三位', page[THIRD], flush=True)
            return
        saved = read_page(self.settings)
        # Battle.__init__ appends absent front slots to the shallow-copied list.
        used = list(self.current.get('usedServant', []))
        used.extend(i for i in range(3) if i not in used)
        if saved!=self.current and saved!=dict(self.current, usedServant=used):
            raise RuntimeError('BBC 配置中途变化，停止导入')
        if self.bbc.state()!=('idle','',self.h):
            raise RuntimeError('BBC 窗口变化或未空闲')
        if page==self.current:
            return
        path = self.write(label,page)
        before = self.settings.stat().st_mtime_ns
        open_file(self.bbc,self.h,path)
        end = time.monotonic()+12
        while time.monotonic()<end:
            time.sleep(.25)
            try:
                if self.settings.stat().st_mtime_ns==before or read_page(self.settings)!=page:
                    continue
            except (ValueError,OSError):
                continue
            state, _, h = self.bbc.state()
            if state=='idle' and h==self.h:
                self.current = page
                print('BBC 已回读第三位',page[THIRD],flush=True)
                return
        raise RuntimeError(f'BBC 策略回读不一致，停止启动。备份目录 {self.directory}')
