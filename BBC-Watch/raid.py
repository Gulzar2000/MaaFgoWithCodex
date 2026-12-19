"""Manual target lock and bounded per-event notes for the seven-tree event."""
from pathlib import Path
import json, datetime, os

ROOT=Path(__file__).resolve().parent/'七树战'
def save(path,data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,path)

def choose(root=ROOT):
    root.mkdir(exist_ok=True)
    path=root/'目标.json'
    old=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    print('上次记录',old or '无')
    print('先核对游戏和 BBC。输入当前树的完整名称及关卡难度，留空取消。')
    target=input('本批唯一目标 > ').strip()
    if not target or len(target)>100: raise ValueError('target required')
    if old.get('status')=='gone' and target==old['target']:
        raise ValueError('已消失的目标不能直接复用')
    save(path,{'target':target,'status':'selected'})
    return target

def context(target,event,root=ROOT):
    notes=root/'经验'
    notes.mkdir(parents=True,exist_ok=True)
    records=[]
    for path in sorted(notes.glob('*.json'),reverse=True):
        try:
            r=json.loads(path.read_text(encoding='utf8'))
            if r['event']==event and r['target']==target and r['lesson']:
                records.append(r['lesson'][:150])
        except (OSError,ValueError,KeyError,TypeError): continue
        if len(records)==3: break
    return {'target':target,'unverified_notes':records}

def record(target,event,answer,root=ROOT):
    status=answer.get('quest','unknown')
    if status not in ('gone','visible','unknown','in_progress'): status='unknown'
    data={'target':target,'status':status,'event':event}
    save(root/'目标.json',data)
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    save(root/'经验'/(stamp+'.json'),dict(data,lesson=answer.get('lesson','')[:200],verified=False))
    if status in ('unknown','gone'):
        print('原关卡已消失，请手动选择下一棵树。' if status=='gone' else '无法确认原关卡，保留目标，等待人工核对。')
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    return status


def remember(target,event,lesson,folder):
    folder.mkdir(exist_ok=True,parents=True)
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    save(folder/(stamp+'.json'),dict(target=target,event=event,lesson=lesson[:200],verified=False))
