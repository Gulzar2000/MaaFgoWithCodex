"""Generate local Chaldea documents and run a single explicit batch."""
from pathlib import Path
import items
import live_log
import argparse, io, json, subprocess, sys, hashlib
import _shared

_shared.ensure()
from bbc_shared.paths import find_adb_exe, find_servant_info_table
from bbc_shared.adb_util import list_authorized_local_devices
from bbc_shared.bbc_profile import index_servants_by_sn
from bbc_shared.planner import (
    is_manual_normal_equip,
    is_support_name,
    normalize_name,
    parse_equip_spec,
)

BASE=Path(__file__).resolve().parent
MAA=BASE/'runtime'
CSV=BASE/'data/羁绊轮换.csv'
CAT=BASE/'data/catalog.json'
EQUIPS=BASE.parent/'agent/custom/equip_list.json'

def plan(source):
    catalog=json.loads(CAT.read_text(encoding='utf8'))
    ces={}
    for ce in catalog['ces']:
        ces.setdefault(normalize_name(ce['name']),set()).add(ce['id'])
    bond_ces={}
    for ce in json.loads(EQUIPS.read_text(encoding='utf-8-sig'))['equips']:
        bond_ces.setdefault(normalize_name(ce['name']),set()).add(int(ce['id']))
    def target(value):
        if not value or is_manual_normal_equip(value): return None
        name,mlb=parse_equip_spec(value)
        if not name: return None
        ids=ces.get(normalize_name(name),bond_ces.get(normalize_name(name),set()))
        if len(ids)!=1: raise ValueError('冠位礼装无法唯一匹配 '+value)
        return dict(id=next(iter(ids)),mlb=mlb)
    people={str(s['id']):s['name'] for s in catalog['servants']}
    from csv_schedule import read_groups
    groups,_=read_groups(source.read_bytes(),compact=True)
    result=[]
    for (start,last),lines in groups:
        group=[row for _,row in lines]
        group=sorted(group,key=lambda a:int(a['位置']))
        if [a['位置'] for a in group]!=list('123456'):
            raise ValueError(f'局次或槽位错误 {start}')
        if len({items.tea_mode(a['茶壶']) for a in group})!=1: raise ValueError('同批茶壶设置冲突')
        slots=[]; manual=[]; empty=[]
        for a in group:
            support=is_support_name(a['从者'])
            if not support and people.get(a['从者ID'])!=a['从者']:
                raise ValueError(a['从者']+' ID 不匹配')
            grand=bool(parse_equip_spec(a.get('冠位礼装',''))[0])
            item={'svtId':0 if support else int(a['从者ID']),'grandSvt':grand}
            if support: item['supportType']='friend'
            if grand and not support:
                # Middle fixed bond CE slot is ignored and kept untouched.
                item['grandTargets']=[target(a.get('普通礼装')),None,target(a.get('冠位礼装'))]
            raw_normal=a['普通礼装']
            name,mlb=parse_equip_spec(raw_normal)
            manual_normal=is_manual_normal_equip(raw_normal)
            if name and not manual_normal:
                ids=ces.get(normalize_name(name),set())
                if len(ids)!=1: raise ValueError('礼装无法唯一匹配 '+name)
                item['equip1']={'id':next(iter(ids)),'limitBreak':mlb}
            if not grand and not support and not name:
                empty.append(len(slots))
            if grand or support or manual_normal or a.get('战斗形象'):
                manual.append([a[k] for k in ('位置','从者','普通礼装','冠位礼装','战斗形象')])
            slots.append(item)
        if sum(is_support_name(a['从者']) for a in group)!=1: raise ValueError('助战槽异常')
        result.append(dict(start=start,end=last,count=last-start+1,empty=empty,manual=manual,ids=[a['从者ID'] for a in group],levels=items.milestones(group),tea=group[0]['茶壶'],
            names=[a['从者'] for a in group],team=dict(onFieldSvts=slots[:3],backupSvts=slots[3:])))
    if not result: raise ValueError('空计划')
    return result

def compatible(a,b,flex_third=False):
    fixed=2 if flex_third else 3
    return a['manual']==b['manual'] and a['ids'][:fixed]==b['ids'][:fixed]

def _ai_recover(record,batch_ref,batch_num,ctx,label):
    import recovery
    record(batch_ref,batch_num,'ai_recover_start',{'label':label,'event':ctx.event})
    res=recovery.recover(ctx)
    if not res.recovered:
        record(batch_ref,batch_num,'ai_recover_fail',{'label':label,'status':res.status,'reason':res.reason})
        raise RuntimeError(f'AI 恢复中止({res.status}): {res.reason}')
    record(batch_ref,batch_num,'ai_recover_ok',{'label':label,'steps':res.steps,'remaining_runs':res.remaining_runs})
    return res

def doctor(csv_path):
    """Read-only environment, template, ADB, and BBC index report (never connects or clicks)."""
    import importlib.util, os, platform
    from maa_paths import ROOT, RESOURCES
    lines = [
        f'Python {platform.python_version()} ({sys.executable})',
        f'ROOT {ROOT}',
        f'RESOURCES {RESOURCES} (base={(RESOURCES/"base").is_dir()}, cn={(RESOURCES/"cn").is_dir()})',
    ]
    for mod in ('cv2', 'numpy', 'PIL'):
        lines.append(f'依赖 {mod}: {"可用" if importlib.util.find_spec(mod) else "缺失"}')
    exe_bin = Path(sys.executable).resolve().parent / 'Lib/site-packages/maa/bin'
    rt_bin = BASE / 'runtime/python/Lib/site-packages/maa/bin'
    maa_bin = exe_bin if exe_bin.is_dir() else rt_bin
    lines.append(f'MaaFW bin: {maa_bin} ({maa_bin.is_dir()})')
    bbc_home = Path(os.environ.get('BBC_HOME', r'E:\game\BBchannel'))
    adb = (
        find_adb_exe([BASE/'runtime/BBchannel/dist/BBchannel64/airtest/core/android/static/adb/windows/adb.exe'],
                     root=ROOT, bbc_dir=BASE/'runtime/BBchannel')
        or find_adb_exe(bbc_dir=bbc_home)
    )
    if adb:
        try:
            devices = list_authorized_local_devices(adb)
            lines.append(f'ADB {adb} | 本地已授权设备: {devices or "无"}')
        except Exception as exc:
            lines.append(f'ADB {adb} | 查询失败: {exc}')
    else:
        lines.append('ADB 未找到')
    batches = None
    if csv_path and Path(csv_path).is_file():
        batches = plan(Path(csv_path))
        lines.append(f'CSV {csv_path} | 批次数: {len(batches)} | 总局数: {sum(b["count"] for b in batches)}')
    try:
        table = find_servant_info_table([BASE/'runtime/BBchannel', bbc_home])
        lines.append(f'BBC 索引 {table}')
        if batches:
            by_sn = index_servants_by_sn(json.loads(table.read_text(encoding='utf-8-sig')))
            front = {sid for b in batches for sid in b['ids'][:3] if sid}
            missing = sorted(sid for sid in front if len(by_sn.get(str(int(sid)), ())) != 1)
            lines.append(f'BBC 自有前排: {len(front)} 个 ID，无法唯一匹配 {len(missing)} 个 {missing or ""}'.rstrip())
    except Exception as exc:
        lines.append(f'BBC 索引: {exc}')
    try:
        import bbc
        from bbc_shared.bbc_tcp import probe as tcp_probe
        host, port = bbc.tcp_endpoint()
        info = tcp_probe(host, port)
        if info is not None:
            dev_avail = bool(info.get('device_available'))
            run_times = (info.get('battle_settings') or {}).get('run_times')
            serial = str((info.get('device_info') or {}).get('serialno', ''))
            lines.append(f'BBC TCP {host}:{port}: 可用 (ready={bool(info.get("ready"))}, device_available={dev_avail}, run_times={run_times}, serial={serial})')
        else:
            lines.append(f'BBC TCP {host}:{port}: 未监听（将使用窗口模式，或先启动带 TCP 补丁的 BBC）')
    except Exception as exc:
        lines.append(f'BBC TCP: {exc}')
    return '\n'.join(lines)

def route_segments(batches, start_batch, through_batch, dream_budget, flex_third, count):
    """One plan for GUI preview, CLI rehearsal and live route execution."""
    if through_batch is None:
        through_batch = len(batches)
    if not 1 <= start_batch <= through_batch <= len(batches):
        raise ValueError('批次区间无效')
    selected = batches[start_batch-1:through_batch]
    if through_batch > start_batch and not all(compatible(selected[0], t, flex_third) for t in selected):
        raise ValueError('区间内固定前排、冠位、助战或手动要求变化')
    counts = [t['count'] if count is None else count for t in selected]
    if any(not 1 <= n <= min(t['count'], 999) for t, n in zip(selected, counts)):
        raise ValueError('批次数量越界')
    segments = items.build_segments(selected, counts, dream_budget, allow_merge=(count is None), start_batch=start_batch)
    return selected, counts, segments

def rehearse(batches, start_batch=1, through_batch=None, dream_budget=0, flex_third=False, count=None):
    _,_,segments=route_segments(batches,start_batch,through_batch,dream_budget,flex_third,count)
    summary = []
    for seg in segments:
        b = seg['batch']
        grand_slots = [
            i+1 for i, item in enumerate(b['team']['onFieldSvts'] + b['team']['backupSvts'])
            if item.get('grandTargets') and any(item['grandTargets'])
        ]
        summary.append({
            'batches': seg['batch_nums'],
            'count': seg['count'],
            'tea': items.tea_mode(b['tea']),
            'bbc_grants': seg['bbc_grants'],
            'post_feed': [f"{m['name']}(Lv.{m['level']})" for m in seg['post_feed']],
            'grand_slots': grand_slots,
            'manual': b['manual'],
        })
    return summary

def plan_directory(batches):
    return BASE/'plans'/hashlib.sha256(json.dumps(batches,ensure_ascii=False).encode()).hexdigest()[:12]

def main():
    if sys.argv[1:2]==['schedule']:
        from scheduler import command_line
        return command_line(sys.argv[2:])
    p=argparse.ArgumentParser(epilog='使用桌面多策略排班请执行 rotation.cmd schedule --help')
    p.add_argument('action',choices=['plan','check','doctor','rehearse','inspect','form','run','teach','chain','dream','grand','reenter'])
    p.add_argument('--blue-budget',type=int,default=0,help='本次重进共允许使用的青铜果实数，不含 BBC 批内补体')
    p.add_argument('--copper-budget',type=int,default=0,help='重进赤铜果实总数，每个 10 AP')
    p.add_argument('--any-apple-budget',type=int,default=0,help='重进果实总数（自动使用赤铜/青铜果实，不含圣晶石）')
    p.add_argument('--route')
    p.add_argument('--resume-loot',action='store_true',help='仅从起始批已完成、BBC 已空闲的战利品页继续，跳过起始批')
    p.add_argument('--attach-running',action='store_true',help='接管已核实的当前 TCP 战斗，仅监控首批剩余局数')
    p.add_argument('--step',choices=['loot','exit','quest','confirm','support'])
    p.add_argument('--through',type=int)
    p.add_argument('--completed-through',type=int,help='首批已确认完成至第几局，保留批末里程碑')
    p.add_argument('--verify-initial',action='store_true',help='首批已组好，先复核队伍')
    p.add_argument('--raid-formation',action='store_true',help='多冠位，自有副冠位需指定两张礼装，沿用游戏形象')
    p.add_argument('--csv',type=Path,default=CSV)
    p.add_argument('--batch',type=int)
    p.add_argument('--count',type=int)
    p.add_argument('--dream-budget',type=int,default=0,help='同一次连续任务允许配置的梦火次数')
    p.add_argument('--dry-run',action='store_true',help='仅校验喂梦火流程并点击取消，不消耗梦火')
    p.add_argument('--slot',type=int,help='指定喂梦火槽位 1..6')
    p.add_argument('--level',type=int,help='指定当前满羁绊等级 10..14')
    p.add_argument('--name',type=str,help='干跑测试时覆盖目标从者名称')
    p.add_argument('--ai-recover',action='store_true',help='chain 模式启用 AI 闭环恢复与续跑')
    p.add_argument('--ai-unlimited',action='store_true',help='取消本次轮换的 AI 恢复任务总次数和每段次数限制')
    p.add_argument('--ai-provider',choices=('codex','agy'),default=None,help='AI 恢复引擎（默认 codex）')
    p.add_argument('--ai-full-access',action='store_true',help='仅本次恢复任务使用完全访问且不请求批准')
    p.add_argument('--ai-budget',type=int,default=10,help='本次全部执行段共享的 AI 任务上限')
    p.add_argument('--quest',default='',help='完整关卡名称及难度，默认使用路线名')
    p.add_argument('--ai-model',type=str,default=None,help='指定 AI 恢复模型（codex 默认 gpt-6.2-sol，agy 默认使用 CLI 配置）')
    p.add_argument('--max-recoveries',type=int,default=3,help='每段允许的最大 AI 自动恢复次数')
    p.add_argument('--still',type=int,default=180,help='AI 监控静止阈值秒数')
    p.add_argument('--progress',type=int,default=600,help='AI 监控次数无变化阈值秒数')
    p.add_argument('--sell-unlocked',action='store_true',help='满仓时变还「从者」选项卡中所有未锁定且可选的卡牌，包括普通从者、芙芙和种火。请提前锁定需要保留的卡牌，变还不可撤销！')
    p.add_argument('--flex-third',action='store_true',help='chain 按 CSV 同步 BBC 第三位，仅限前两人操作的普通策略')
    import bbc
    bbc.add_transport_args(p)
    args=p.parse_args()
    if args.attach_running and (args.action!='chain' or not args.ai_recover or args.resume_loot or
            args.count is not None or args.verify_initial):
        p.error('接管运行中战斗需要普通 chain --ai-recover')
    if args.completed_through is not None or args.raid_formation or args.verify_initial:
        if args.action!='chain' or args.resume_loot or args.count is not None:
            p.error('仅支持正常 chain')
    if args.raid_formation and not args.flex_third: p.error('需要 --flex-third')
    bbc.apply_transport_args(args)
    if args.flex_third and args.action!='chain': p.error('--flex-third 仅用于 chain')
    if args.sell_unlocked and args.action not in ('chain','reenter'): p.error('--sell-unlocked 限 chain/reenter')
    if args.sell_unlocked:
        print('满仓时变还「从者」选项卡中所有未锁定且可选的卡牌，包括普通从者、芙芙和种火。请提前锁定需要保留的卡牌，变还不可撤销！')
    if args.ai_recover and args.action!='chain': p.error('--ai-recover 仅用于 chain')
    if args.max_recoveries<1 or args.max_recoveries>20: p.error('--max-recoveries 需在 1..20')
    if args.resume_loot and (args.action!='chain' or args.dream_budget):
        p.error('战利品续接仅用于未配置梦火的 chain')
    if args.any_apple_budget<0 or (args.any_apple_budget and (args.blue_budget or args.copper_budget or args.action not in ('chain','reenter'))):
        p.error('仅 chain/reenter 可指定非负任意果实额度，不可混用蓝/赤铜果实预算')
    if args.copper_budget<0 or (args.copper_budget and (args.blue_budget or args.action not in ('chain','reenter'))):
        p.error('仅 chain/reenter 可指定非负赤铜果实额度，不可混用蓝苹果')
    if args.any_apple_budget:
        fruit,amount,fruit_name='any_apple',args.any_apple_budget,'任意果实(不含圣晶石)'
    elif args.copper_budget:
        fruit,amount,fruit_name='copper',args.copper_budget,'赤铜果实'
    else:
        fruit,amount,fruit_name='blue',args.blue_budget,'青铜果实'
    if args.blue_budget<0 or (args.blue_budget and args.action not in ('chain','reenter')):
        p.error('蓝苹果预算仅用于 chain 或 reenter，且不得为负')
    if args.dream_budget and args.action!='chain': p.error('梦火预算仅用于 chain')
    if args.dream_budget and args.count is not None: p.error('缩短局数的实验不允许按原计划喂梦火')
    if args.dry_run and args.action!='dream': p.error('--dry-run 仅用于 dream')
    if any(x is not None for x in (args.slot,args.level,args.name)) and args.action!='dream':
        p.error('--slot/--level/--name 仅用于 dream')
    if (args.slot is None)!=(args.level is None): p.error('--slot 和 --level 需同时指定')
    if args.slot is not None and not 1<=args.slot<=6: p.error('--slot 需在 1..6')
    if args.level is not None and not 10<=args.level<15: p.error('--level 需在 10..14')
    if args.action=='teach':
        import route
        if not args.route or not args.step: p.error('指定 --route 和 --step')
        return route.teach(args.route,args.step)
    if args.action=='reenter':
        import bbc,route,refill,datetime
        if not args.route: p.error('请用 --route 指定录制的原关卡')
        refs=route.load(args.route,allow_direct=True) if args.sell_unlocked else route.load(args.route)
        mutex=bbc.lock()
        if input(f'从列表重进 {args.route}，允许{fruit_name} {amount} 个，不开战。输入 ENTER > ')!='ENTER': return
        def log_refill(event,left):
            with (route.directory(args.route)/'refill.jsonl').open('a',encoding='utf8') as f:
                print(json.dumps([datetime.datetime.now().isoformat(),event,left]),file=f)
        route.advance(refs,refill.Budget(amount,kind=fruit),log_refill,start='quest',sell_unlocked=args.sell_unlocked)
        return
    if args.action=='doctor':
        print(doctor(args.csv))
        return
    if args.action=='rehearse':
        batches=plan(args.csv)
        result=rehearse(batches,args.batch or 1,args.through or len(batches),args.dream_budget,args.flex_third,args.count)
        for seg in result:
            print(seg)
        return
    import os
    expected=os.environ.get("BBC_WATCH_CSV_SHA256")
    batches=plan(args.csv)
    if expected and hashlib.sha256(args.csv.read_bytes()).hexdigest()!=expected:
        raise RuntimeError("CSV 已变化，请重新预览。")
    directory=plan_directory(batches)
    directory.mkdir(parents=True,exist_ok=True)
    for i,b in enumerate(batches,1):
        (directory/f'{i:03}.json').write_text(json.dumps(b,ensure_ascii=False,indent=2),encoding='utf8')
        if args.action=='plan': print(i,b['start'],b['end'],b['count'],*b['names'],'茶壶',items.tea_mode(b['tea']),'等级',b['levels'])
    print(directory,flush=True)
    if args.action=='plan': return
    bridge=[sys.executable,'-B','-X','utf8',str(BASE/'maa_bridge.py')]
    if args.action=='check':
        subprocess.run(bridge+['check',str(directory)],cwd=BASE,check=True,timeout=180)
        return
    if not args.batch or not 1<=args.batch<=len(batches): p.error('指定 --batch')
    b=batches[args.batch-1]
    count=b['count'] if args.count is None else args.count
    if not 1<=count<=min(999,b['count']): p.error('次数超出批次')
    import observer as o
    if args.action=='inspect':
        import io
        from bbc_shared.cn_profile import identify_pil
        raw=o.frame()
        print('页面识别',identify_pil(raw),flush=True)
        buf=io.BytesIO()
        raw.save(buf,format='PNG')
        subprocess.run(bridge+['inspect',str(directory/f'{args.batch:03}.json')],input=buf.getvalue(),cwd=BASE,check=True,timeout=90)
        return
    from bbc import state,execute,lock
    mutex=lock()
    if args.action=='dream':
        if state()[0]!='idle' or not o.foreground(): raise RuntimeError('需要 BBC 空闲、游戏在前台队伍确认页')
        path=directory/f'{args.batch:03}.json'
        if args.slot is not None:
            pos=args.slot-1
            if args.name is not None:
                targets=[{'slot':pos,'svt_id':'','name':args.name,'level':args.level}]
            else:
                if not b['ids'][pos]: p.error('指定槽位为助战，不可喂梦火')
                targets=[{'slot':pos,'svt_id':b['ids'][pos],'name':b['names'][pos],'level':args.level}]
        else:
            targets=[
                {'slot':pos,'svt_id':sid,'name':b['names'][pos],'level':b['levels'][sid]}
                for pos,sid in enumerate(b['ids'])
                if sid and sid in b['levels']
            ]
            if not targets:
                raise RuntimeError(f'第 {args.batch} 批没有需要喂梦火的从者（测试单槽请指定 --slot 和 --level）')
        if not args.dry_run:
            print('准备自动喂梦火并复核',targets,flush=True)
            if input('确认执行自动喂梦火并复核请输入 DREAM > ')!='DREAM': return
        cmd=bridge+['dream_fire',str(path),o.SERIAL,json.dumps(targets,ensure_ascii=False)]
        if args.dry_run: cmd.append('--dry-run')
        subprocess.run(cmd,cwd=BASE,check=True,timeout=300)
        return
    if args.action=='chain':
        import route,datetime,refill,recovery
        ai_budget=recovery.Budget(None if args.ai_unlimited else args.ai_budget)
        ai_provider=recovery.normalize_provider(args.ai_provider)
        target=args.quest.strip() or args.route
        if args.ai_recover:
            recovery.find_ai_exe(ai_provider)
            print(f"{recovery.provider_label(ai_provider)} 恢复目标",target,"任务上限",ai_budget.limit or '不限',"完全访问" if args.ai_full_access else "只读沙箱")
        budget=refill.Budget(amount,kind=fruit)
        print('跨批重进总预算',fruit_name,budget.remaining,'每次最多 1 个。BBC 批内补体另计。')
        if not args.route or not args.through or not args.batch<args.through<=len(batches):
            p.error('指定 --route 和 --through 结束批次')
        refs=route.load(args.route,allow_direct=True) if args.sell_unlocked else route.load(args.route)
        if args.raid_formation:
            selected=batches[args.batch-1:args.through]
            for row in selected:
                if row['ids'][:2]!=b['ids'][:2] or row['manual'][:2]!=b['manual'][:2] or '' not in row['ids'][:2]:
                    raise ValueError('固定主攻或助战发生变化')
                slots=row['team']['onFieldSvts']+row['team']['backupSvts']
                for pos,name,ce,grand,form in row['manual'][2:]:
                    targets=slots[int(pos)-1].get('grandTargets')
                    if is_manual_normal_equip(ce) or (grand and not (targets and targets[2])):
                        raise ValueError('副冠位或普通礼装需要手动设置')
                    if form: print('沿用游戏形象，请核对',name,form)
            counts=[row['count'] for row in selected]
            segments=items.build_segments(selected,counts,args.dream_budget,allow_merge=False,start_batch=args.batch)
            for segment in segments:
                segment['bbc_grants']=[0]*6
        else:
            selected,counts,segments=route_segments(batches,args.batch,args.through,args.dream_budget,args.flex_third,args.count)
        if args.completed_through is not None:
            if not b['start']<=args.completed_through<b['end']: p.error('已完成局数不在首批内')
            delta=args.completed_through-b['start']+1
            counts[0]-=delta
            segments[0]['count']-=delta
        if args.flex_third:
            import flex
            sync=flex.Sync(bbc,directory,attach=True) if args.attach_running else flex.Sync(bbc,directory)
            pages=flex.profiles(sync.original,sync.servants,selected,raid=args.raid_formation)
            print('BBC 将按批同步第三位',[page[flex.THIRD] for page in pages],'原策略备份',sync.directory/'original.json')
        subprocess.run(bridge+['check',str(directory)],cwd=BASE,check=True,timeout=180)
        log=directory/'history.jsonl'
        if expected:
            from scheduler import progress
            if progress().get("phase") not in (None,"done"):
                raise RuntimeError("仍有多策略任务需要核对。")
            previous=log.read_text(encoding="utf8").splitlines()[-1:] if log.exists() else []
            if previous!=json.loads(os.environ["BBC_WATCH_HISTORY"]):
                raise RuntimeError("预览后执行记录已变化，请重新预览。")
        if args.resume_loot:
            if len(segments)<2 or len(segments[0]['batch_nums'])!=1:
                raise RuntimeError("起始段已合并，不能跳过多批。请重新核对续接区间。")
            last=json.loads(log.read_text(encoding='utf8').splitlines()[-1])
            if last[1:]!=[args.route,args.batch,counts[0],'complete'] or state()[0]!='idle' or not route.matches(o.frame(),'loot',refs):
                raise RuntimeError('战利品页、BBC 或最近完成记录不符')
            print('跳过已完成批',args.batch,'剩余局数',sum(counts[1:]))
        print('各段执行计划',[(seg['batch_nums'],seg['count'],items.tea_mode(seg['batch']['tea']),seg['bbc_grants'],[f"{m['name']}(Lv.{m['level']})" for m in seg['post_feed']]) for seg in segments])
        print('请核对原关卡、固定前排、三张冠位礼装、助战及 BBC 补体设置',b['manual'],b['tea'])
        print('路线',args.route,'每段次数',[seg['count'] for seg in segments],'共',sum(seg['count'] for seg in segments),'次。仅验证普通礼装图标，无法证明满破。')
        if input('确认开始连续实验请输入 CHAIN > ')!='CHAIN': return
        def record(batch_ref,n,status,extra=None):
            entry=[datetime.datetime.now().isoformat(),args.route,batch_ref,n,status]
            if extra is not None: entry.append(extra)
            with log.open('a',encoding='utf8') as f:
                print(json.dumps(entry,ensure_ascii=False),file=f)
            if status=='complete':
                panel.complete()
            elif status!='remaining':
                label=live_log.event_label(status)
                panel.show(label,f'{label} {extra or ""}',error=status=='ai_recover_fail')
            print('路线记录',args.route,'批次',batch_ref,status,n,flush=True)
        from scheduler import Step, dispatch
        def check_stop():
            if expected and hashlib.sha256(args.csv.read_bytes()).hexdigest()!=expected:
                raise RuntimeError('运行期间 CSV 已变化，已暂停。')
            stop=os.environ.get('BBC_WATCH_STOP_FILE')
            if stop and Path(stop).exists():
                raise RuntimeError('已在安全边界停止，请核对历史记录。')

        refs['bbc_support']=True
        dismissed_by_pause=False
        def _wait_user_resume(batch_ref,num,remaining_left,detail,*,boundary=False):
            extra={'remaining':remaining_left}
            if boundary: extra['boundary']='after_batch'
            record(batch_ref,num,'user_paused',extra)
            panel.enter_pause(detail)
            def on_resume_check():
                s,body,cur=state()
                if s!='idle':
                    return False,f'BBC 当前为 {s}（{body or "非空闲"}），请先确保 BBC 空闲且无弹窗'
                if bbc.is_tcp_handle(cur):
                    try:
                        _,_,_,st_now,_,_=bbc._tcp_snapshot()
                        bbc._check_tcp_device(st_now)
                    except Exception as exc:
                        return False,str(exc)
                if not o.foreground():
                    return False,'请先将游戏窗口切回前台，停在 BBC 点开始可直接接手的界面'
                return True,''
            panel.wait_resume(check=check_stop,on_resume_check=on_resume_check)
            record(batch_ref,num,'user_resumed',extra)
        def run_segment(seg_idx,seg):
            nonlocal dismissed_by_pause
            first,last_num=seg['first_batch_num'],seg['last_batch_num']
            label=str(first) if first==last_num else f'{first}–{last_num}'
            end=batches[last_num-1]['end'] if args.count is None else sum(counts[:seg_idx+1])
            panel.begin(f'第 {label} / {len(batches)} 批',end,seg['count'])
            if seg_idx:
                panel.show('正在重进关卡')
            if args.flex_third and seg_idx==0:
                if args.attach_running:
                    if sync.current[flex.THIRD]!=pages[0][flex.THIRD]:
                        raise RuntimeError('运行中的 BBC 第三位与接管计划不一致')
                else:
                    sync.apply(args.batch,pages[0])
            if seg_idx>0:
                prev_seg=segments[seg_idx-1]
                if args.resume_loot and seg_idx==1:
                    record(args.batch,counts[0],'resume_loot')
                elif dismissed_by_pause:
                    dismissed_by_pause=False
                elif execute('dismiss')!=0:
                    if not args.ai_recover or not bbc.dismiss_stop_dialog():
                        raise RuntimeError('无法关闭 BBC 完成弹窗')
                if args.flex_third:
                    num=seg['first_batch_num']
                    sync.apply(num,pages[num-args.batch])
                def log_refill(event,left):
                    record(prev_seg['batch_nums'],prev_seg['last_batch_num'],event,{'remaining':left})
                try:
                    route.advance(refs,budget,log_refill,sell_unlocked=args.sell_unlocked,check=check_stop)
                except Exception as exc:
                    import burn
                    if isinstance(exc,burn.BurnError) or not args.ai_recover: raise
                    import recovery
                    _ai_recover(record,prev_seg['batch_nums'],prev_seg['last_batch_num'],recovery.RecoveryContext(
                        mode='chain',event='route_advance_failed',detail=str(exc)[:200],quest_hint=target,check=check_stop,budget=ai_budget,full_access=args.ai_full_access,
                        route_name=args.route,route_refs=refs,fruit_budget=budget,log_refill=log_refill,
                        expect_bbc_running=False,provider=ai_provider,model=args.ai_model,bridge_cmd=bridge,
                    ),'route')
                if state()[0]!='idle' or not o.foreground(): raise RuntimeError('游戏或 BBC 未就绪')
                check_stop()
                if prev_seg['post_feed']:
                    prev_path=directory/f"{prev_seg['last_batch_num']:03}.json"
                    if json.loads(prev_path.read_text(encoding='utf8'))!=batches[prev_seg['last_batch_num']-1]:
                        raise RuntimeError('批次文件变化')
                    record(prev_seg['batch_nums'],prev_seg['last_batch_num'],'dream_pending',prev_seg['post_feed'])
                    subprocess.run(bridge+['dream_fire',str(prev_path),o.SERIAL,json.dumps(prev_seg['post_feed'],ensure_ascii=False)],cwd=BASE,check=True,timeout=300)
                    record(prev_seg['batch_nums'],prev_seg['last_batch_num'],'dream_complete',prev_seg['post_feed'])
            attaching=args.attach_running and seg_idx==0
            if not attaching and (state()[0]!='idle' or not o.foreground()): raise RuntimeError('游戏或 BBC 未就绪')
            first_num=seg['first_batch_num']
            batch_ref=first_num if len(seg['batch_nums'])==1 else seg['batch_nums']
            def seg_log_refill(event,left):
                record(batch_ref,first_num,event,{'remaining':left})
            path=directory/f'{first_num:03}.json'
            if json.loads(path.read_text(encoding='utf8'))!=batches[first_num-1]: raise RuntimeError('批次文件变化')
            if attaching:
                last=json.loads(log.read_text(encoding='utf8').splitlines()[-1])
                if last[1:]!=[args.route,batch_ref,seg['count'],'pending']:
                    raise RuntimeError('没有对应批次的运行记录')
                s,_,handle,status,_,_=bbc._tcp_snapshot()
                bbc._check_tcp_device(status)
                live_count=bbc._tcp_run_times(status)
                if (s!='running' or state()[2]!=handle or not o.foreground() or
                    status.get('task_name')!='FGObattle' or not status.get('device_running') or
                    type(live_count)!=int or not 1<=live_count<=seg['count']):
                    raise RuntimeError('当前战斗或局数不匹配，禁止接管')
                record(batch_ref,first_num,'ai_attached',{'remaining':live_count})
                panel.sync_attached(live_count, live_count+sum(s['count'] for s in segments[1:]))
                print('AI 恢复已启用，接管当前批次剩余',live_count,'局',flush=True)
            try:
                if not attaching:
                    mode='verify' if seg_idx==0 and (args.completed_through is not None or args.verify_initial) else 'form'
                    panel.show('正在核对编队' if mode=='verify' else '正在编队')
                    subprocess.run(bridge+[mode,str(path),o.SERIAL],cwd=BASE,check=True,timeout=720 if args.raid_formation else 300)
            except Exception as exc:
                if not args.ai_recover: raise
                import recovery
                _ai_recover(record,batch_ref,first_num,recovery.RecoveryContext(
                    mode='chain',event='form_failed',detail=str(exc)[:200],quest_hint=target,check=check_stop,budget=ai_budget,full_access=args.ai_full_access,
                    route_name=args.route,route_refs=refs,batch_path=path,batch_obj=seg['batch'],fruit_budget=budget,
                    log_refill=seg_log_refill,expect_bbc_running=False,
                    provider=ai_provider,model=args.ai_model,bridge_cmd=bridge,
                ),'form')
            check_stop()
            # Unmerged raid segments handle all milestones after completion.
            if args.raid_formation:
                if not bbc.is_tcp_handle(state()[2]) or bbc.tcp_call('get_settings')['apple_type'] not in ('gold','silver','blue','copper'):
                    raise RuntimeError('需确认 TCP 和苹果类型')
            if not attaching:
                if seg_idx>0:
                    panel.show('返回助战页，由 BBC 选择正式助战')
                    route.return_to_support(seg['batch'],refs,check_stop)
                items.set_fire(bbc,seg['batch'],seg['bbc_grants'])
                record(batch_ref,seg['count'],'pending')
            if not (args.ai_recover or args.sell_unlocked or panel.allow_pause):
                if execute('run',seg['count'],43200)!=0: raise RuntimeError('BBC 未正常结束，禁止自动重跑')
            else:
                import recovery
                recoveries=0
                remaining=launch_count=live_count if attaching else seg['count']
                local_retries=0
                def observe_count(value):
                    nonlocal remaining
                    if value is None: return
                    if not 0<=value<=remaining:
                        raise RuntimeError("BBC 次数与已观察到的剩余次数冲突，请核对")
                    if value!=remaining:
                        remaining=value
                        record(batch_ref,first_num,"remaining",{"remaining":value})
                original_handle=state()[2]
                if not attaching and execute('start',remaining,43200)!=0:
                    if not args.ai_recover: raise RuntimeError('BBC 启动失败')
                    recoveries+=1
                    res=_ai_recover(record,batch_ref,first_num,recovery.RecoveryContext(
                        mode='chain',event='start_failed',detail='BBC start failed',quest_hint=target,check=check_stop,budget=ai_budget,full_access=args.ai_full_access,
                        remaining_runs=remaining,handle=original_handle,ceiling=remaining,route_name=args.route,route_refs=refs,batch_path=path,
                        batch_obj=seg['batch'],bbc_grants=seg['bbc_grants'],fruit_budget=budget,
                        log_refill=seg_log_refill,expect_bbc_running=True,
                        provider=ai_provider,model=args.ai_model,bridge_cmd=bridge,
                    ),'bbc_start')
                    remaining=res.remaining_runs or remaining
                while True:
                    _,_,cur_h=state()
                    if args.ai_recover and (not cur_h or cur_h!=original_handle):
                        raise RuntimeError("BBC 实例变化，请人工核对")
                    rc,event,body=bbc.wait_with_monitor(
                        cur_h,43200,still_limit=args.still,progress_limit=args.progress,
                        detect_full=args.sell_unlocked,
                        on_count=observe_count if (args.ai_recover or panel.allow_pause) else None,
                        pause_requested=panel.pause_requested if panel.allow_pause else None,
                    )
                    if rc==0: break
                    check_stop()
                    if event=='user_paused':
                        while True:
                            _wait_user_resume(
                                batch_ref,first_num,remaining,
                                f'第 {label} 批剩余 {remaining} 局 · 操作完成后回到 BBC 点开始可直接接手的界面，点击「继续刷本」',
                            )
                            original_handle=state()[2]
                            if execute('start',remaining,43200)==0:
                                launch_count=remaining
                                local_retries=0
                                break
                            panel.show('BBC 启动失败，保持暂停','请确认当前画面与 BBC 状态后再次点击「继续刷本」',error=True)
                        continue
                    if args.raid_formation and event=='halt' and '从者羁绊满级大于等于10级' in body:
                        if remaining!=1 or not seg['batch']['levels']:
                            raise RuntimeError('非预期羁绊达标，请核对实际已完成局数')
                        import raid_entry
                        raid_entry.finish_bond(route.directory(args.route),refs,check_stop)
                        record(batch_ref,seg['count'],'bond_result')
                        break
                    if remaining==0: raise RuntimeError('剩余为零但没有完成凭据，请人工核对')
                    if event=='inventory' and args.sell_unlocked:
                        import burn
                        def verify():
                            subprocess.run(bridge+['verify',str(path),o.SERIAL],cwd=BASE,check=True,timeout=120)
                            route.return_to_support(seg['batch'],refs,check_stop)
                        remaining=launch_count=burn.resume(cur_h,refs,budget,seg_log_refill,min(launch_count,remaining+1),verify)
                        continue
                    if not args.ai_recover: raise RuntimeError(f'BBC 停止 {event}')
                    if event in ("replaced","missing","ambiguous") or not cur_h:
                        raise RuntimeError("BBC 实例丢失或已变化，暂停核对")
                    if event=="stalled" and local_retries<2:
                        import watch
                        im=watch.capture()
                        if im is not None and watch.guarded_retry(im,cur_h):
                            local_retries+=1
                            record(batch_ref,first_num,"network_retry",{"attempt":local_retries})
                            continue
                    if not args.ai_unlimited and recoveries>=args.max_recoveries:
                        record(batch_ref,first_num,'ai_recover_fail',{'event':event,'reason':'exceeded max_recoveries'})
                        raise RuntimeError(f'BBC 异常 {event} 且已达最大 AI 恢复次数')
                    recoveries+=1
                    rem_guess=bbc.read_remaining_count(None)
                    res=_ai_recover(record,batch_ref,first_num,recovery.RecoveryContext(
                        mode='chain',event=event,detail=(body or '')[:200],quest_hint=target,check=check_stop,budget=ai_budget,full_access=args.ai_full_access,
                        remaining_runs=rem_guess,ceiling=remaining,handle=cur_h,route_name=args.route,route_refs=refs,batch_path=path,
                        batch_obj=seg['batch'],bbc_grants=seg['bbc_grants'],fruit_budget=budget,
                        log_refill=seg_log_refill,expect_bbc_running=True,
                        provider=ai_provider,model=args.ai_model,bridge_cmd=bridge,
                    ),f'bbc_{event}')
                    if res.remaining_runs is not None:
                        observe_count(res.remaining_runs)
                        launch_count=remaining
            record(batch_ref,seg['count'],'complete')
            if panel.pause_requested() and seg_idx+1<len(segments):
                if execute('dismiss')!=0:
                    if not args.ai_recover or not bbc.dismiss_stop_dialog():
                        raise RuntimeError('无法关闭 BBC 完成弹窗')
                dismissed_by_pause=True
                _wait_user_resume(
                    batch_ref,last_num,0,
                    f'第 {label} 批已完成 · 操作完成后回到战利品页或地图界面，点击「继续刷本」进入下一批',
                    boundary=True,
                )
            return Step.NEXT
        total=batches[-1]['end'] if args.count is None else sum(counts)
        planned_runs=sum(seg['count'] for seg in segments[1 if args.resume_loot else 0:])
        title=args.route+(' · AI 恢复'+('不限次' if args.ai_unlimited else '已启用') if args.ai_recover else '')
        with live_log.window(title,total,allow_pause=True,target_runs=planned_runs) as panel:
            dispatch(segments,1 if args.resume_loot else 0,run_segment,check_stop)
            panel.finish(True)
        return
    if state()[0]!='idle' or not o.foreground(): raise RuntimeError('需要 BBC 空闲、游戏在前台队伍确认页')
    if args.action=='grand':
        return subprocess.run(bridge+['grand',str(directory/f'{args.batch:03}.json'),o.SERIAL],cwd=BASE,check=True,timeout=200)
    print('请核对未指定礼装、助战、形象，茶壶将按计划切换',b['manual'],b['tea'],flush=True)
    path=directory/f'{args.batch:03}.json'
    subprocess.run(bridge+['form',str(path),o.SERIAL],cwd=BASE,check=True,timeout=300)
    if args.action=='run':
        print('请核对游戏内队伍、满破状态、关卡、BBC 策略和体力设置。')
        if input(f'确认启动 {count} 次请输入 RUN > ')!='RUN': return
        subprocess.run(bridge+['verify',str(path),o.SERIAL],cwd=BASE,check=True,timeout=120)
        items.set_fire(bbc,b,[0]*6)
        with live_log.window('单批刷本',count) as panel:
            panel.begin(f'第 {args.batch} 批',count,count)
            rc=execute('run',count,43200)
            if rc==0: panel.complete()
            panel.finish(rc==0)
        sys.exit(rc)

if __name__=='__main__': main()


