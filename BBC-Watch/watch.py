"""Monitor one batch. Only explicitly enabled recovery modes may resume BBC."""
import argparse, datetime, json, time, threading, queue, logging, sys
from PIL import ImageChops, ImageStat
import observer as obs
from incident import diagnose, BASE
import raid

def check():
    state,body,h=obs.observe()
    scores={}
    counter=None
    if state=='alive':
        state,scores=obs.button(h)
        if state=='running':
            counter=obs.ImageGrab.grab(window=h).resize((800,580)).crop((207,300,291,329)).convert('L')
    return state,body,h,scores,counter

def bounded_check():
    # PrintWindow may block in an unresponsive process. Only one pending read.
    global pending
    if pending is None:
        q=queue.Queue()
        def read():
            try: q.put(check())
            except Exception: q.put(('unknown','',None,{},None))
        threading.Thread(target=read,daemon=True).start()
        pending=q
    try:
        result=pending.get(timeout=4)
        pending=None
        return result
    except queue.Empty:
        return 'hung','',None,{},None

pending=None

def difference(a,b):
    return ImageStat.Stat(ImageChops.difference(a,b)).mean[0]

class Batch:
    def __init__(self):
        self.armed=False
        self.previous=None
        self.since=0
        self.counter=None
        self.progress=None
        self.picture=None
        self.change=None
        self.lost=None
        self.window=None

    def observe(self,state,h,counter,now,limit):
        if state!=self.previous:
            self.previous,self.since=state,now
            logging.info('BBC %s',state)
        if state in ('complete','disconnected','halt','dialog'): return state
        if self.window and h and h!=self.window: return 'replaced'
        if state=='running':
            self.armed=True
            self.window=h
            if counter is None:
                if self.progress is None:
                    self.progress=now
            elif isinstance(counter,int) and not isinstance(counter,bool):
                if self.counter is None or counter!=self.counter:
                    self.progress,self.counter=now,counter
                    logging.info('检测到开始运行或次数栏变化')
            elif self.counter is None or isinstance(self.counter,int) or difference(counter,self.counter)>1.3:
                self.progress,self.counter=now,counter
                logging.info('检测到开始运行或次数栏变化')
            if self.progress is not None and now-self.progress>=limit: return 'no_progress'
        elif state=='idle':
            if self.armed and now-self.since>=10: return 'unexpected_idle'
        elif now-self.since>=30:
            return state
        return None

    def game(self,im,now,limit):
        if im is None:
            if self.lost is None: self.lost=now
            if now-self.lost>=45: return 'device_lost'
            return None
        self.lost=None
        small=im.convert('L').resize((96,54))
        if self.picture is None or difference(small,self.picture)>4:
            self.picture,self.change=small,now
        elif now-self.change>=limit: return 'stalled'
        return None

def capture():
    try: return obs.frame()
    except (OSError,ValueError): return None

def guarded_retry(original,h):
    target=obs.retry_target(original)
    if not target: return False
    if isinstance(h,str) and h.startswith('tcp://'):
        import bbc
        state,_,current=bbc.state()
    else:
        state,_,current,_,_=bounded_check()
    if state!='running' or current!=h: return False
    fresh=capture()
    if fresh is None or fresh.size!=original.size or obs.retry_target(fresh)!=target: return False
    if difference(original.convert('L').resize((128,72)),fresh.convert('L').resize((128,72)))>2: return False
    if not obs.foreground(): return False
    x,y=target
    obs.adb(f'shell:input tap {x} {y}')
    return True

def monitor(args):
    batch=Batch()
    deadline=time.monotonic()+args.hours*3600
    calls=0
    use_tcp=bool(getattr(args,'use_tcp',False))
    if use_tcp:
        import bbc
        from bbc_shared.bbc_tcp import BBCError, classify_popups
        init_state,_,_=bbc.state()
        if init_state in ('missing','ambiguous'):
            logging.error('需要先启动带 TCP 接口的 BBchannel')
            return 2
    elif obs.observe()[0] in ('missing','ambiguous'):
        logging.error('需要先打开且只打开一个 BBchannel 64 位主窗口')
        return 2
    target=raid.choose() if getattr(args,'raid',False) else None
    recover_mode=getattr(args,'recover',False)
    route_refs=None
    sell=getattr(args,'sell_unlocked',False)
    if sell:
        logging.warning('满仓时变还「从者」选项卡中所有未锁定且可选的卡牌，包括普通从者、芙芙和种火。请提前锁定需要保留的卡牌，变还不可撤销！')
        import burn, refill
        budget=refill.Budget(args.blue_budget)
        def record(event,value):
            logging.warning('%s %s',event,value)
    if (recover_mode or sell) and getattr(args,'route',None):
        import route
        route_refs=route.load(args.route,allow_direct=sell)
    recoveries=0
    max_recoveries=getattr(args,'max_recoveries',3)
    import recovery
    ai_provider=recovery.normalize_provider(getattr(args,'ai_provider',None))
    ai_label=recovery.provider_label(ai_provider)
    seen_popups={}
    last_adb=-10.0
    halted_since=None
    logging.info('正在监听，等待 BBC 运行。Ctrl+C 退出监控，不会停止 BBC。')
    while time.monotonic()<deadline:
        im=None
        if use_tcp:
            try:
                state,body,h,status,_,popups=bbc._tcp_snapshot()
                bbc._merge_popups(seen_popups,popups)
                counter=bbc._tcp_run_times(status) if status.get('device_running') else None
            except (OSError,BBCError) as exc:
                state,body,h,status,counter='missing',str(exc),None,{},None
            now=time.monotonic()
            running=bool(status.get('device_running'))
            if running:
                halted_since=None
                event=batch.observe(state,h,counter,now,args.progress)
                if now-last_adb>=5.0:
                    last_adb=now
                    im=capture()
                    if not event:
                        event=batch.game(im,time.monotonic(),args.still)
            elif batch.armed:
                if halted_since is None:
                    halted_since=now
                ps,pb=classify_popups(list(seen_popups.values()))
                if (ps and now-halted_since>=0.8) or now-halted_since>=1.8:
                    event=ps or 'unexpected_idle'
                    body=pb or body
                    seen_popups.clear()
                    halted_since=None
                else:
                    event=None
            else:
                event=batch.observe(state,h,counter,now,args.progress)
                if event in ('complete','halt','disconnected','dialog'):
                    seen_popups.clear()
            if sell and h and (running or halted_since is not None or (state in ('halt','unexpected_idle') and batch.window in (None,h)) or event in ('halt','unexpected_idle')) and event!='replaced':
                if im is None and (now-last_adb>=5.0 or halted_since is not None or state=='halt' or event in ('halt','unexpected_idle')):
                    last_adb=now
                    im=capture()
                if im is not None and burn.overflow(im):
                    ctrl_lock=bbc.lock()
                    try:
                        burn.resume(h,route_refs,budget,record)
                    finally:
                        obs.k.CloseHandle(obs.w.HANDLE(ctrl_lock))
                    batch=Batch()
                    seen_popups.clear()
                    halted_since=None
                    continue
            if not event:
                time.sleep(0.25 if halted_since is not None else 0.3)
                continue
        else:
            state,body,h,_,counter=bounded_check()
            now=time.monotonic()
            event=batch.observe(state,h,counter,now,args.progress)
            if not event and state=='running':
                im=capture()
                event=batch.game(im,time.monotonic(),args.still)
            if sell and h and (state=='running' or (state=='halt' and batch.window in (None,h))) and event!='replaced':
                if im is None: im=capture()
                if burn.overflow(im):
                    import bbc
                    ctrl_lock=bbc.lock()
                    try:
                        burn.resume(h,route_refs,budget,record)
                    finally:
                        obs.k.CloseHandle(obs.w.HANDLE(ctrl_lock))
                    batch=Batch()
                    continue
            if not event:
                time.sleep(5)
                continue
        if event=='complete':
            logging.info('已完成设定次数，正常结束。')
            return 0
        logging.warning('停止或异常 %s %s',event,body[:400])
        if recover_mode:
            if not h or event in ("replaced","missing","ambiguous") or (batch.window and batch.window!=h):
                logging.error("BBC 连接或实例变化，暂停核对。")
                return 1
            if recoveries>=max_recoveries or time.monotonic()>=deadline:
                logging.error('已达最大 AI 自动恢复次数 (%s) 或超时，停止监控。',max_recoveries)
                return 1
            import bbc, recovery
            if event=="stalled" and not calls and im is not None and guarded_retry(im,h):
                calls+=1
                batch=Batch()
                continue
            quest_hint=(getattr(args,'quest','') or target or getattr(args,'route','') or '')
            model=getattr(args,'model',None)
            logging.info('正在启动 %s (%s) 闭环恢复...',ai_label,model or 'default')
            ctrl_lock=bbc.lock()
            try:
                ctx=recovery.RecoveryContext(
                    mode='watch',
                    event=event,
                    detail=body[:200],
                    quest_hint=quest_hint,handle=h,full_access=getattr(args,"ai_full_access",False),
                    ceiling=batch.counter if isinstance(batch.counter,int) else None,
                    route_name=getattr(args,'route',None),
                    route_refs=route_refs,
                    expect_bbc_running=True,
                    provider=ai_provider,
                    model=model,
                )
                res=recovery.recover(ctx)
            finally:
                obs.k.CloseHandle(ctrl_lock)
            logging.info('AI 恢复结果 status=%s recovered=%s steps=%s reason=%s trace=%s',
                         res.status,res.recovered,res.steps,res.reason,res.trace_dir)
            if target and res.quest_status=='gone':
                raid.record(target,event,{'quest':'gone','lesson':''})
            if res.recovered:
                recoveries+=1
                batch=Batch()
                batch.armed=True
                batch.window=bbc.state()[2]
                batch.progress=batch.change=batch.since=time.monotonic()
                time.sleep(5)
                continue
            logging.warning('AI 恢复未成功，请人工核查：%s | %s',res.reason,res.next_step)
            return 1
        if event=='unexpected_idle':
            logging.warning('可能是手动停止，不自动恢复。')
        if args.local:
            logging.info('本地模式，不调用 Codex。')
            return 1
        if calls>=2 or time.monotonic()>=deadline: return 1
        if args.image and im is None: im=capture()
        allow=bool(args.retry and event=='stalled' and not calls and im is not None and obs.retry_target(im))
        # Never submit raw dialog text. Only send the local classification.
        report={'event':event,'bbc':state,'retry_allowed':allow,
                'keywords':[word for word in ('网络','连接','苹果','体力','羁绊','宝具','助战','识别','令咒','次数','队伍','超时','维护','闪退','手动','崩溃') if word in body],
                'seconds_without_count_change':int(now-batch.progress) if batch.progress is not None else None}
        logging.info('正在调用 %s，附游戏截图 %s',ai_label,bool(args.image and im is not None))
        calls+=1
        if target:
            report['raid']=raid.context(target,event)
        answer=diagnose(report,im if args.image else None,model=getattr(args,'model',None),provider=ai_provider)
        logging.info('%s %s',ai_label,json.dumps(answer,ensure_ascii=False))
        if target:
            raid.record(target,event,answer)
            logging.warning('本批监控结束，请先确认 BBC 已停。手动核对目标后重新启动七树战值守。')
            return 1
        if allow and answer['action']=='retry_network' and time.monotonic()<deadline and guarded_retry(im,h):
            logging.info('已点一次重试，继续核对次数变化，禁止再次点击。')
            batch.picture=None
            time.sleep(5)
            continue
        logging.warning('已结束本次监控，未操作 BBC。请核查游戏和 BBC 状态。')
        return 1
    logging.warning('监控时限已到。BBC 独立运行，请检查其剩余次数。')
    return 2

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--probe',action='store_true')
    p.add_argument('--local',action='store_true')
    p.add_argument('--image',action='store_true')
    p.add_argument('--retry',action='store_true')
    p.add_argument('--raid',action='store_true')
    p.add_argument('--recover',action='store_true')
    p.add_argument('--ai-provider',choices=('codex','agy'),default=None,help='AI 引擎（默认 codex）')
    p.add_argument('--ai-full-access',action='store_true',help='仅本次自动恢复使用完全访问')
    p.add_argument('--model',type=str,default=None)
    p.add_argument('--quest',type=str,default='')
    p.add_argument('--route',type=str,default=None)
    p.add_argument('--max-recoveries',type=int,default=3)
    p.add_argument('--hours',type=float,default=12)
    p.add_argument('--still',type=int,default=180)
    p.add_argument('--progress',type=int,default=600)
    p.add_argument('--sell-unlocked',action='store_true',help='满仓时变还「从者」选项卡中所有未锁定且可选的卡牌，包括普通从者、芙芙和种火。请提前锁定需要保留的卡牌，变还不可撤销！')
    p.add_argument('--blue-budget',type=int,default=0)
    import bbc
    bbc.add_transport_args(p)
    args=p.parse_args()
    bbc.apply_transport_args(args)
    if args.sell_unlocked and not args.route: p.error('--sell-unlocked 需指定原关 --route')
    if args.blue_budget<0 or (args.blue_budget and not args.sell_unlocked): p.error('青铜果实预算仅用于变还后重进')
    if args.recover and (args.local or args.retry): p.error('--recover cannot combine with --local or --retry')
    if args.recover:
        args.image=True
        if not (args.quest or args.route or args.raid or args.probe):
            args.quest=input("输入原关卡完整名称与难度 > ").strip()
            if not args.quest: p.error("自动恢复需要原关卡信息")
    if args.max_recoveries<1 or args.max_recoveries>20: p.error('invalid --max-recoveries')
    if args.raid and (not args.image or args.retry or args.local): p.error('--raid requires --image only')
    if args.retry and (not args.image or args.local): p.error('--retry requires --image and Codex')
    if not 0<args.hours<=48 or args.still<30 or args.progress<args.still: p.error('invalid limits')
    probe_state,_,probe_h=bbc.state()
    args.use_tcp=bbc.is_tcp_handle(probe_h) or bbc.get_mode()=='tcp'
    if args.probe:
        if args.use_tcp:
            im=capture()
            print('BBC',probe_state,'TCP',probe_h or bbc.tcp_handle(),'ADB',obs.SERIAL,'FGO',im.size if im else 'unavailable')
            return 0 if im and probe_state not in ('missing','hung','ambiguous','unknown') else 2
        state,_,_,scores,_=bounded_check()
        im=capture()
        print('BBC',state,scores,'ADB',obs.SERIAL,'FGO',im.size if im else 'unavailable')
        return 0 if im and state not in ('missing','hung','ambiguous','unknown') else 2
    obs.k.CreateMutexW.restype=obs.w.HANDLE
    obs.k.SetLastError(0)
    lock=obs.k.CreateMutexW(None,False,r'Local\BBCWatchSingleBatch')
    if not lock or obs.k.GetLastError()==183:
        print('已有监控实例或互斥锁不可用。')
        return 2
    logs=BASE/'logs'
    logs.mkdir(exist_ok=True)
    path=logs/datetime.datetime.now().strftime('%Y%m%d-%H%M%S.log')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s',
        handlers=[logging.StreamHandler(),logging.FileHandler(path,encoding='utf-8')])
    try: return monitor(args)
    except KeyboardInterrupt:
        logging.info('已手动退出监控。')
        return 130
    except Exception as exc:
        logging.error('监控结束，异常 %s：%s',type(exc).__name__,exc)
        return 2

if __name__=='__main__': sys.exit(main())

