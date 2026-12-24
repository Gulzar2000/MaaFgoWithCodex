"""Consumable policy shared between planning and the two local runtimes."""
import _shared

_shared.ensure()
from bbc_shared.planner import EMPTY_VALUES as EMPTY, parse_flag as flag, is_support_name, parse_bond_level, parse_tea_mode

tea_mode = parse_tea_mode

def milestones(rows):
    levels={}
    for a in rows:
        value=a.get('本段到达等级','').strip()
        if not value or is_support_name(a['从者']): continue
        level=parse_bond_level(value,strict_prefix=True)
        if level is None: raise ValueError('无法识别等级 '+value)
        if 10<=level<15: levels[a['从者ID']]=level
    return levels

def allowances(batches,counts,budget):
    if budget<0 or len(counts)!=len(batches): raise ValueError('梦火预算或批次错误')
    result=[]
    for idx,b in enumerate(batches):
        grants=[0]*6
        if budget and counts[idx]==b['count']:
            future={sid for later in batches[idx+1:] for sid in later['ids'] if sid}
            for pos,sid in enumerate(b['ids']):
                if sid in future and sid in b['levels']:
                    grants[pos]=1
        result.append(grants)
    if sum(map(sum,result))>budget: raise ValueError('计划所需梦火超过本次预算，请缩短执行区间')
    return result

def same_setup(a,b):
    return (
        a['team']==b['team']
        and a['empty']==b['empty']
        and a['manual']==b['manual']
        and tea_mode(a['tea'])==tea_mode(b['tea'])
    )

def build_segments(batches,counts,budget,allow_merge=True,start_batch=1):
    if budget<0 or len(counts)!=len(batches): raise ValueError('梦火预算或批次错误')
    per_batch_milestones=[]
    for idx,b in enumerate(batches):
        needed=[]
        if budget and counts[idx]==b['count']:
            future={sid for later in batches[idx+1:] for sid in later['ids'] if sid}
            for pos,sid in enumerate(b['ids']):
                if sid and sid in future and sid in b['levels']:
                    needed.append({
                        'slot':pos,
                        'svt_id':sid,
                        'name':b['names'][pos],
                        'level':b['levels'][sid],
                    })
        per_batch_milestones.append(needed)
    if sum(len(x) for x in per_batch_milestones)>budget:
        raise ValueError('计划所需梦火超过本次预算，请缩短执行区间')
    segments=[]
    for idx,b in enumerate(batches):
        batch_num=start_batch+idx
        needed=per_batch_milestones[idx]
        if (
            segments
            and allow_merge
            and budget>0
            and segments[-1]['post_feed']
            and counts[idx]==b['count']
            and same_setup(segments[-1]['batch'],b)
            and segments[-1]['count']+counts[idx]<=999
        ):
            seg=segments[-1]
            seg['mid_milestones'].extend(seg['post_feed'])
            seg['batch_nums'].append(batch_num)
            seg['last_batch_num']=batch_num
            seg['count']+=counts[idx]
            seg['post_feed']=list(needed)
            for m in needed:
                seg['bbc_grants'][m['slot']]+=1
        else:
            grants=[0]*6
            for m in needed:
                grants[m['slot']]+=1
            segments.append({
                'batch_nums':[batch_num],
                'first_batch_num':batch_num,
                'last_batch_num':batch_num,
                'batch':b,
                'count':counts[idx],
                'bbc_grants':grants,
                'post_feed':list(needed),
                'mid_milestones':[],
            })
    for seg in segments:
        if any(g>5 for g in seg['bbc_grants']):
            raise ValueError('单段梦火次数超过 BBC 上限')
    return segments

def set_fire(bbc,batch,values):
    if len(values)!=6 or any(isinstance(x,bool) or not isinstance(x,int) or not 0<=x<=5 for x in values):
        raise ValueError('梦火次数非法')
    support=batch['ids'].index('')
    if support not in (0,1,2) or values[support]: raise RuntimeError('助战必须在前排且额度必须为零')
    s,_,h=bbc.state()
    if s!='idle': raise RuntimeError('BBC 未空闲')
    if support==2 and (any(values) or not (isinstance(h,str) and h.startswith('tcp://'))):
        raise RuntimeError('第三位助战仅支持 TCP 段间喂梦火，段中额度必须为零')
    if isinstance(h,str) and h.startswith('tcp://'):
        if not any(values):
            print('BBC TCP 模式跳过梦火面板改写（本段梦火上限全为 0，请确认 BBC 梦火上限已清零）',flush=True)
            return
        win_h=bbc.win_handle() if hasattr(bbc,'win_handle') else None
        if not win_h:
            raise RuntimeError('BBC TCP 接口暂不支持直接设置段中梦火上限，请保持 BBC 窗口可见并展开梦火面板，或将 --dream-budget 设为 0')
        h=win_h
    bbc.focus(h,'idle')
    im=bbc.o.ImageGrab.grab(window=h).convert('RGB').resize((800,580))
    # 3.95 expanded settings panel. Never click arrows or checkboxes.
    for i,x in enumerate((338,388,439,490,540,591)):
        if i==support: continue
        if min(im.getpixel((x+6,378)))<200: raise RuntimeError('请展开 BBC 梦火设置面板')
    for i,x in enumerate((338,388,439,490,540,591)):
        if i==support: continue
        bbc.click(h,x,383)
        old=bbc.read(h)
        if not old.isdigit() or int(old)>5: raise RuntimeError('梦火输入框校验失败')
        if old!=str(values[i]): bbc.put(h,str(values[i]))
    print('BBC 梦火上限',values,flush=True)


def parse_level(value):
    return parse_bond_level(value, strict_prefix=False)

def candidates(seg):
    needs,unknown=[],[]
    for m in seg.members:
        cap,met=flag(m.maxed),flag(m.met)
        level=parse_level(m.level)
        target=parse_level(m.met) if met is None else None
        if cap is True or parse_level(m.maxed)==15 or level==15 or target==15: continue
        if (m.maxed not in EMPTY and cap is None) or (m.level not in EMPTY and level is None):
            unknown.append(m.sid)
            continue
        if level is None: level=target
        if level is not None:
            if 10<=level<=14: needs.append((m.sid,m.name,level))
        elif met is True or (met is None and m.met not in EMPTY):
            unknown.append(m.sid)
    return needs,unknown

def dream_notice(seg,c):
    if not c["dreamfire"]: return ""
    needs,unknown=candidates(seg)
    notes=[f"{name}（ID {sid}，羁绊 {lv}）" for sid,name,lv in needs]
    if unknown: notes.append("达标信息需核实的 ID "+ "、".join(unknown))
    if notes: return "梦火已暂停。请人工核对并处理后回到关卡页。"+"、".join(notes)
    return ""
