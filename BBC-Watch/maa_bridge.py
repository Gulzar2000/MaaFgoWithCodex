import sys,os,json
from pathlib import Path
base=Path(__file__).resolve().parent
import _shared

_shared.ensure()
from bbc_shared.paths import find_adb_exe
from maa_paths import ROOT as p, RESOURCES
from bbc_shared.planner import is_manual_normal_equip
from items import tea_mode
import dream_fire
sys.path[:0]=[str(p/'agent'),str(p/'agent/custom')]
exe_binary=Path(sys.executable).resolve().parent/'Lib/site-packages/maa/bin'
binary=exe_binary if exe_binary.is_dir() else base/'runtime/python/Lib/site-packages/maa/bin'
os.environ['MAAFW_BINARY_PATH']=str(binary)
from maa.resource import Resource
from maa.library import Library
from maa.agent.agent_server import AgentServer
Library.open(binary,agent_server=False)
from maa.toolkit import Toolkit
Toolkit.init_option(".")
res=Resource()
print("resource")
AgentServer.custom_action=staticmethod(res.custom_action)
AgentServer.custom_recognition=staticmethod(res.custom_recognition)
import formation_action as f
import teapot_action as tea
# Upstream treats absent as success. A scheduled batch needs a confirmed state.
initial=tea.TeapotRunner._initial
def strict_initial(self):
    value=initial(self)
    if value.kind not in ('bar','popup') or type(value.enabled) is not bool:
        raise tea.TeapotUnconfirmed('没有明确的茶壶开关')
    return value
tea.TeapotRunner._initial=strict_initial
from maa.tasker import Tasker
from maa.controller import AdbController
for layer in ['base','cn']:
 if not res.post_bundle(RESOURCES/layer).wait().succeeded: raise RuntimeError(layer)
print('loaded',res.custom_action_list)

from types import SimpleNamespace
def prepare(path):
    a=f.AutoFormationFromChaldea()
    a.context=SimpleNamespace(get_node_data=lambda n:{'attach':{'resource_package':'cn'}},tasker=SimpleNamespace(stopping=False),run_recognition=lambda *args,**kwargs:None)
    a.auto_equip=True
    a._init_paths()
    data=f.fetch_share_data(str(path.resolve()))[0]
    a.expected=a._build_expected(data)
    a.slot_names=data.get('names',[])
    a.empty_slots=data.get('empty',[])
    a.manual_normal_slots={
        int(row[0])-1 for row in data.get('manual',[]) if is_manual_normal_equip(row[2])
    }
    for i in a.empty_slots:
        e=a.expected[i]
        if not 0<=i<6 or e['kind']!='LOCAL' or e['grand_svt'] or e['equip_id']:
            raise ValueError('不可卸下此槽位礼装')
    a._load_equip_database()
    a._prepare_target_templates()
    import grand
    a.grands={}
    for i,item in enumerate(data['team']['onFieldSvts']+data['team']['backupSvts']):
        targets=item.get('grandTargets')
        if isinstance(targets,list) and len(targets)==3:
            targets=[targets[0],None,targets[2]]
        if targets and any(targets):
            if len(targets)!=3 or not a.expected[i]['grand_svt'] or a.expected[i]['kind']!='LOCAL':
                raise ValueError('冠位槽无效')
            a.grands[i]=grand.Editor(a,targets)
    for e in a.expected:
        if e['kind']=='LOCAL' and not e['grand_svt'] and e['equip_id'] and e.get('equip_status')!='ready':
            raise ValueError((path.name,e['slot']+1,e['equip_id'],e.get('equip_status')))
    return a

class NormalEquipMismatch(RuntimeError):
    pass


def verify(a, *, check_equips=True):
    if not a._on_formation_confirm_page(): raise RuntimeError('未识别到队伍确认页')
    layout=a._detect_slots_stable()
    if not layout or a._first_mismatch(layout) is not None: raise RuntimeError('从者不一致')
    if not check_equips:
        return
    for i in a.empty_slots:
        if not a._wait_for_empty_equip_slot(i): raise RuntimeError(f'槽位 {i+1} 未卸下礼装')
    for e in a.expected:
        if e['kind']=='LOCAL' and not e['grand_svt'] and e['equip_id']:
            if not a._equip_matches_slot_stable(e['slot'],e['equip_id'])[0]:
                i=e['slot']
                name=a.slot_names[i] if i<len(a.slot_names) else str(e['svt_id'])
                ce=a._get_equip_info(e['equip_id']) or {}
                limit='满破' if e.get('equip_limit_break') else '不限满破'
                raise NormalEquipMismatch(
                    f"普通礼装未通过复核：从左数第{i+1}位（从1开始），{name}，"
                    f"目标「{ce.get('name','未知')}」ID {e['equip_id']}，要求{limit}。"
                    f"请检查第{i+1}位礼装槽，禁止将位置再加一。"
                )

def main():
    mode,path=sys.argv[1],Path(sys.argv[2])
    if mode=='check':
        paths=sorted(path.glob('*.json'))
        if not paths: raise ValueError('no teams')
        node='执行自动编队'
        if not res.override_pipeline({node:{'next':[],'on_error':[]}}): raise RuntimeError(node)
        if res.get_node_data(node)['next']: raise RuntimeError('意外的后续任务')
        for file in paths: prepare(file)
        print('通过 MaaFgo 导入及模板预检',len(paths))
        return
    if mode not in ('form','verify','inspect','dream_fire','grand'): raise ValueError(mode)
    a=prepare(path)
    if mode=='inspect':
        import cv2,numpy as np
        frame=cv2.imdecode(np.frombuffer(sys.stdin.buffer.read(),np.uint8),cv2.IMREAD_COLOR)
        frame=cv2.resize(frame,(1280,720),interpolation=cv2.INTER_AREA)
        a._shot=lambda:frame
        a._init_scale()
        if not a._on_formation_confirm_page():
            print('当前画面未识别到队伍确认页，禁止编队')
            return
        print([(e['kind'],e['svt_id']) for e in a._detect_slots()])
        return
    default_adb=base/'runtime/BBchannel/dist/BBchannel64/airtest/core/android/static/adb/windows/adb.exe'
    bbc_home=Path(os.environ.get('BBC_HOME',r'E:\game\BBchannel'))
    adb_path=(
        find_adb_exe([default_adb],root=p,bbc_dir=base/'runtime/BBchannel')
        or find_adb_exe(bbc_dir=bbc_home)
        or default_adb
    )
    serial=sys.argv[3]
    matched=next((d for d in Toolkit.find_adb_devices() if d.address==serial),None)
    if matched is None:
        matched=next((d for d in Toolkit.find_adb_devices(adb_path) if d.address==serial),None)
    if matched is not None:
        ctrl=AdbController(adb_path,matched.address,matched.screencap_methods,matched.input_methods,matched.config)
    else:
        ctrl=AdbController(adb_path,serial)
    if not ctrl.post_connection().wait().succeeded: raise RuntimeError('ADB')
    if not ctrl.set_screenshot_target_short_side(720): raise RuntimeError('scale')
    if not ctrl.post_screencap().wait().succeeded: raise RuntimeError('screencap')
    task=Tasker()
    if not task.bind(res,ctrl): raise RuntimeError('bind')
    a.controller=ctrl
    def fresh():
        if not ctrl.post_screencap().wait().succeeded: raise RuntimeError('截图失败')
        return f._norm_img(ctrl.cached_image)
    a._shot=fresh
    a.context.tasker=task
    a._init_scale()
    if not a._on_formation_confirm_page(): raise RuntimeError('需要队伍确认页')
    if mode=='dream_fire':
        a.dream_serial=serial
        targets=json.loads(sys.argv[4])
        dry_run='--dry-run' in sys.argv[5:]
        results=dream_fire.execute_via_maa(a,res,task,targets,dry_run=dry_run)
        print('梦火结果',json.dumps(results,ensure_ascii=False))
        return
    if mode=='form':
        replace=f.AutoFormationFromChaldea._replace_equips
        def replace_with_empty(self):
            for i in a.empty_slots:
                e=self.expected[i]
                if e['kind']!='LOCAL' or e['grand_svt'] or e['equip_id']: return False
                if not self._is_empty_equip_slot(self._shot(),i):
                    if self._unequip_relocatable_equip(i)!='released': return False
            return replace(self)
        f.AutoFormationFromChaldea._replace_equips=replace_with_empty
        layout=a._detect_slots_stable()
        # A specified reward CE lets the editor verify an auxiliary Grand.
        # Preserve manually equipped carriers in their existing slots.
        def pinned(e):
            if e['kind']=='SUPPORT': return True
            if not e['grand_svt']: return False
            editor=a.grands.get(e['slot'])
            return e['slot'] in a.manual_normal_slots or not (editor and editor.targets[2])
        if not layout or any(pinned(e) and not a._matches(e,layout[e['slot']]) for e in a.expected):
            raise RuntimeError('请先手动设置正确的冠位和助战位置')
        f.AutoFormationFromChaldea._try_clear_formation=lambda self:'skipped'
        node='执行自动编队'
        config={node:{'attach':{'resource_package':'cn','chaldea_import_source':str(path.resolve()),'auto_equip':True,
            'equip_missing_policy':'skip','use_support_substitution':False},'next':[],'on_error':[]}}
        if not task.post_task(node,config).wait().succeeded: raise RuntimeError('编队失败')
    if mode!='grand':
        verify(a,check_equips=mode!='form' or not a.grands)
    grand_changed=False
    for slot,editor in a.grands.items():
        layout=a._detect_slots_stable()
        if not layout or not a._matches(a.expected[slot],layout[slot]):
            raise RuntimeError('冠位从者位置不符')
        if editor.run(slot,change=mode!='verify'):
            grand_changed=True
    if mode=='grand':
        if not a.grands: raise RuntimeError('没有指定自有冠位礼装')
        return
    if a.grands:
        try:
            verify(a)
        except NormalEquipMismatch:
            if mode!='form' or not grand_changed:
                raise
            # A Grand slot may have held the ordinary CE during the first pass.
            print('冠位换装后重试一次尚未匹配的普通礼装',flush=True)
            if not task.post_task(node,config).wait().succeeded:
                raise RuntimeError('普通礼装重试失败')
            verify(a)
            for slot,editor in a.grands.items():
                editor.run(slot,change=False)
    desired=tea_mode(json.loads(path.read_text(encoding='utf8'))['tea'])
    config={tea.CONFIG_NODE:{'attach':{'use_teapot':desired}}}
    if not task.post_task('原生战斗-校验茶壶',config).wait().succeeded:
        raise RuntimeError('茶壶状态未确认，禁止启动 BBC')
    if not a._on_formation_confirm_page(): raise RuntimeError('茶壶设置后未回到确认页')
    print('茶壶',desired)
    print('从者和指定礼装图标通过。请人工复核未指定项、助战、形象和普通礼装满破。')

if __name__=='__main__': main()
