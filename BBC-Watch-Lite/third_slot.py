"""BBC-Watch flex 的被动位规则适配。只读国服 SN 表，处理用户导出的单页 JSON。"""
from pathlib import Path
from functools import lru_cache
from config_store import read_json
import hashlib
from solo_front import CHOICES

def enabled(c,page):
    return c.get('third') in CHOICES or c.get('third','auto')=='sync' or (c.get('third','auto')=='auto' and page['assistIdx']!=2 and page['servant_2_name']=='岸波白野(男性)')

def table(c):
    roots=[]
    if c.get('bbc_dir'): roots.append(Path(c['bbc_dir']))
    if c.get('bbc_exe'): roots.append(Path(c['bbc_exe']).parent)
    for root in roots:
        for d in (root,*root.parents[:2]):
            f=d/'servant_info_CH.json'
            if f.is_file(): return f
    raise ValueError('请在 BBC 目录选择含 servant_info_CH.json 的文件夹。')

@lru_cache(maxsize=3)
def index(path,digest):
    data=read_json(path)
    by_id={}
    for name,item in data.items():
        if isinstance(item,dict) and str(item.get('SN','')).isdigit():
            by_id.setdefault(str(int(item['SN'])),[]).append(name)
    return by_id

def lookup(c):
    p=table(c)
    return index(p,hashlib.sha256(p.read_bytes()).digest())

def sync(c,page,seg):
    if page.get('server')!='CH' or page['assistIdx'] not in (0,1) or page.get('specialKeys') or not page.get('round1_turns'):
        raise ValueError('第三位同步需要国服普通周回，助战位为 1 或 2。')
    for key,actions in page.items():
        if not key.startswith('round') or not actions or key.endswith('_turns'): continue
        if key.endswith(('_skill','_extraSkill')):
            for item in actions:
                a=item if isinstance(item,list) else [item]
                if len(a) in (1,2) and a[0] in (1,2,3,4,5,6,10,11,12) and (len(a)==1 or a[1] in (1,2)): continue
                raise ValueError(key+' 可能操作第三位或换人，无法安全同步。')
        elif not (key.endswith('_np') and all(x in (1,2) for x in actions)):
            raise ValueError(key+' 可能依赖第三位，无法安全同步。')
    people=lookup(c)
    fixed=2-page['assistIdx']
    ids={m.slot:str(int(m.sid)) for m in seg.members}
    if page[f'servant_{fixed-1}_name'] not in people.get(ids[fixed],[]):
        raise ValueError(f'第 {seg.key} 局第 {fixed} 位与 BBC 固定打手 ID 不符。')
    names=people.get(ids[3],[])
    if len(names)!=1: raise ValueError(f'第 {seg.key} 局 BBC 无法唯一匹配第 3 位 ID {ids[3]}，请核对国服索引。')
    return names[0]
