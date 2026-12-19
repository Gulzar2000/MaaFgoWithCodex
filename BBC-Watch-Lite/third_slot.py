"""BBC-Watch flex 的被动位规则适配。只读国服 SN 表，处理用户导出的单页 JSON。"""
from pathlib import Path
from functools import lru_cache
from config_store import read_json
import hashlib
import _shared

_shared.ensure()
from bbc_shared.bbc_profile import (
    SOLO_CHOICES as CHOICES,
    index_servants_by_sn,
    resolve_passive_third,
)
from bbc_shared.paths import find_servant_info_table

def enabled(c,page):
    return c.get('third') in CHOICES or c.get('third','auto')=='sync' or (c.get('third','auto')=='auto' and page['assistIdx']!=2 and page['servant_2_name']=='岸波白野(男性)')

def table(c):
    roots=[]
    if c.get('bbc_dir'): roots.append(Path(c['bbc_dir']))
    if c.get('bbc_exe'): roots.append(Path(c['bbc_exe']).parent)
    return find_servant_info_table(roots)

@lru_cache(maxsize=3)
def index(path,digest):
    return index_servants_by_sn(read_json(path))

def lookup(c):
    p=table(c)
    return index(p,hashlib.sha256(p.read_bytes()).digest())

def sync(c,page,seg):
    people=lookup(c)
    ids={m.slot:str(int(m.sid)) for m in seg.members}
    front_ids=[ids.get(i+1,'') for i in range(3)]
    return resolve_passive_third(page,people,front_ids)
