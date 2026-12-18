"""双模板判定满仓。只允许独立进程执行逐张整理。"""
from pathlib import Path
import ast,json,subprocess,time,tempfile,sys
from functools import lru_cache
from config_store import asset,resource_root,DATA

@lru_cache(maxsize=1)
def samples():
    from adb_viewport import load_png
    return [(x,y,load_png(asset('overflow/'+n+'.png'))) for n,x,y in [('full',441,147),('enter',271,449)]]

def overflow(im):
    if im.shape[:2]!=(720,1280): return False
    for x,y,t in samples():
        h,w=t.shape[:2]
        if abs(im[y:y+h,x:x+w].astype('int16')-t).mean(axis=(0,1)).max()>7: return False
    return True

def files(c):
    root=Path(c['root']).resolve()
    custom=root/'agent/custom'
    res=resource_root(c)
    python=root/'python'
    if not (python/'python.exe').is_file():
        python=root/'BBC-Watch/runtime/python'
    exe=python/'python.exe'
    code=custom/'expball_action.py'
    pipeline=res/'base/pipeline/搓丸子整理.json'
    for p in (code,custom/'expball_policy.py',custom/'expball_catalog.json',pipeline,res/'base/pipeline/整理礼物盒.json',exe,python/'Lib/site-packages/maa/bin'):
        if not p.exists(): raise ValueError('缺少 '+p.name+'，满仓时仅暂停。')
    source=code.read_text(encoding='utf-8-sig')
    runner=next((n for n in ast.parse(source).body if isinstance(n,ast.ClassDef) and n.name=='ExpballRunner'),None)
    funcs={n.name:ast.get_source_segment(source,n) for n in getattr(runner,'body',[]) if isinstance(n,ast.FunctionDef) and n.name in ('cleanup_experience_once','storage_capacity','sell_experience_card')}
    if len(funcs)!=3 or not all(k in funcs['cleanup_experience_once'] for k in ('storage_capacity','sell_experience_card','require_selection','候选','存储')):
        raise ValueError('本机 MaaFgo 缺少兼容的逐张种火核对流程。')
    guards=source+(custom/'expball_policy.py').read_text(encoding='utf-8-sig')
    if not all(k in guards for k in ('睿智的猛火' ,'睿智的业火','未锁定','已锁定')):
        raise ValueError('无法核实种火名称和锁定检查。')
    if not all(k in pipeline.read_text(encoding='utf-8-sig') for k in ('四星经验值候选','五星经验值候选','保管室容量','提交存储')):
        raise ValueError('种火识别节点不全。')
    return root,res,exe

def handle(c,remaining):
    return '已暂停。请核对仓库并回到原关卡。'+('本段局数需核对。' if remaining is None else f'本段剩余 {remaining} 局。')

def process(c,d,guard,log):
    root,res,exe=files(c)
    if c['storage']=='sell' and c['stars']!=[4]: raise ValueError('仅支持单独勾选四星。')
    for _ in range(2):
        guard()
        if not overflow(d.shot()) or d.original!=(720,1280):
            raise ValueError('自动整理需要 1280×720 原图，同时识别到持有上限提示及变还入口。')
        time.sleep(.25)
    DATA.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        folder=Path(tmp)
        script=folder/'worker.py'
        script.write_bytes(asset('ember_worker.py'))
        options=dict(root=str(root),res=str(res),adb=str(d.exe.resolve()),serial=d.serial,sell=c['storage']=='sell')
        (folder/'job.json').write_text(json.dumps(options),encoding='utf8')
        guard()
        with (folder/'log').open('wb') as out:
            p=subprocess.Popen([str(exe),'-B','-X','utf8',str(script)],cwd=folder,stdout=out,stderr=out,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                until=time.monotonic()+180
                while p.poll() is None:
                    guard()
                    if time.monotonic()>until: raise TimeoutError('整理超时，请核实卡牌状态。')
                    if (folder/'ready').exists() and not (folder/'go').exists():
                        if not overflow(d.shot()): raise ValueError('满仓画面变化。')
                        d.tap(345,474)
                        time.sleep(1.6)
                        (folder/'go').touch()
                    time.sleep(.4)
            finally:
                if p.poll() is None: p.kill();p.wait()
        if p.returncode or not (folder/'result').exists():
            raise RuntimeError('整理未确认，请检查游戏。'+(folder/'log').read_text(encoding='utf8',errors='replace')[-350:])
        log((folder/'result').read_text(encoding='utf8'))

def back(form,view,count):
    from vision import centre
    for i in range(1,count+1):
        key='route'+str(i)
        view.require(key)
        for _ in range(2):
            form.wait(lambda im:view.marked(im,key),f'满仓回程第 {i} 步',12)
            time.sleep(.25)
        form.tap(centre(view.marks[key][0]))
    for _ in range(2):
        form.expect('map',timeout=15)
        time.sleep(.25)
