"""开刷前只读核对，不连接 ADB，不点击游戏，不启动 BBC。"""
import hashlib
from pathlib import Path
from team_files import describe
from bbc_client import BBC
from adb_viewport import endpoint
from formation_changer import FormationChanger
from vision import Vision
from scheduler_engine import Engine, progress
from config_store import sample_path

def review(c,s,one=True):
    rows=[]
    def check(name,target,fn):
        try:rows.append([name,True,fn(),target])
        except Exception as e:rows.append([name,False,str(e) or type(e).__name__,target])
    if s.digest==hashlib.sha256(sample_path().read_bytes()).hexdigest():
        return [['演示排班',False,'请先换成自己的 CSV，示例只能演练。','schedule']]
    def state():
        e=Engine(c,s)
        e.verify_config()
        return f"从第 {e.p['index']+1} 段核对。"
    saved=progress()
    first=saved['index'] if saved.get('csv')==s.digest else c['start_segment']-1
    if first<0 or first>=len(s.segments):
        return [['起始段',False,'请在运行页核对起始段和旧进度。','run']]
    groups=s.segments[first:first+1 if one else None]
    def team():
        for seg in groups:describe(c,seg,True)
        return f'已核对 {len(groups)} 段。请在 BBC 确认助战筛选与苹果。'
    def device():
        endpoint(c['serial'].strip())
        if not Path(c['adb']).is_file():raise ValueError('请选择 adb.exe。')
        Vision(c).require('entry',c['entry'])
        return '已设置设备地址、ADB 和进本点。'
    def resources():
        FormationChanger(c,None,Vision(c),lambda _:None).preflight(groups)
        if c['ember']=='store':
            import ember_handler
            ember_handler.files(c)
        return '已找到所需识图文件。'
    def idle():
        if c['host'].strip() not in ('localhost','127.0.0.1','::1'):raise ValueError('请选择本机 BBC。')
        try: BBC(c).idle()
        except OSError as exc:raise ValueError('请先打开带 TCP 接口的 BBC 并核对端口。') from exc
        return 'BBC 已就绪且空闲。'
    check('配队','team',team)
    check('设备与取样','device',device)
    check('图库','device',resources)
    check('连接','team',idle)
    if saved or rows[0][1]:check('进度','run',state)
    return rows
