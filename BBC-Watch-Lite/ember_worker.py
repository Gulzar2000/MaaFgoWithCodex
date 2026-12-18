"""由调度器在 Maa 自带的 Python 中运行。独立的单次 CustomAction。"""
import json,sys,os,time
from pathlib import Path

class Full(Exception): pass

def clean(base,ctx,allow):
    class Single(base):
        checked=False
        def storage_capacity(self):
            first=super().storage_capacity()
            time.sleep(.35)
            second=super().storage_capacity()
            if type(first)!=int or type(second)!=int or first!=second or first<0:
                raise RuntimeError('两次读取容量不一致')
            if not self.checked:
                self.checked=True
                if first==0: raise Full()
            return first
        def sell_experience_card(self,*args,**kw):
            if not self.selling or not allow or self.sold or self.stored:
                raise RuntimeError('未获准变还')
            self.require_selection(1,'搓丸子整理-贩卖已选数量')
            self.selling=False
            return super().sell_experience_card(*args,**kw)
    def make(sell):
        r=Single(ctx,dict(make_ball=False,store4=not sell,store5=not sell,sell4=sell,sell5=False,
                          sell_servants=False,sell_wz=False,aqf=False,draw_fp=False))
        r.selling=sell
        return r
    r=make(False)
    try:
        if not r.cleanup_experience_once(store=True) or r.stored!=1 or r.sold:
            raise RuntimeError('没有确认存入一张种火，不转入变还')
        result='已存入一张种火。'
    except Full:
        if not allow or r.sold or r.stored: raise RuntimeError('保管室容量为零，暂停')
        r=make(True)
        if not r.cleanup_experience_once(store=False) or r.sold!=1 or r.stored:
            raise RuntimeError('未确认变还一张四星种火')
        result='已变还一张四星种火。'
    r.return_main()
    return result

def main():
    folder=Path(__file__).parent
    c=json.loads((folder/'job.json').read_text())
    root=Path(c['root'])
    sys.path[:0]=[str(root/'agent'),str(root/'agent/custom')]
    binary=Path(sys.executable).parent/'Lib/site-packages/maa/bin'
    os.environ['MAAFW_BINARY_PATH']=str(binary)
    from maa.library import Library
    from maa.resource import Resource
    from maa.agent.agent_server import AgentServer
    Library.open(binary,agent_server=False)
    from maa.toolkit import Toolkit
    from maa.tasker import Tasker
    from maa.controller import AdbController
    from maa.custom_action import CustomAction
    Toolkit.init_option('.')
    res=Resource()
    AgentServer.custom_action=staticmethod(res.custom_action)
    AgentServer.custom_recognition=staticmethod(res.custom_recognition)
    from expball_action import ExpballRunner
    results=[]
    @res.custom_action('ShiftOneEmber')
    class Once(CustomAction):
        called=False
        def run(self,context,argv):
            if Once.called: return CustomAction.RunResult(success=False)
            Once.called=True
            results.append(clean(ExpballRunner,context,c['sell']))
            return CustomAction.RunResult(success=True)
    for layer in ('base','cn'):
        if not res.post_bundle(Path(c['res'])/layer).wait().succeeded: raise RuntimeError(layer)
    node='ShiftOneEmber'
    if not res.override_pipeline({node:dict(recognition='DirectHit',action='Custom',custom_action=node,next=[],on_error=[],max_hit=1)}):
        raise RuntimeError('无法注册单卡任务')
    ctrl=AdbController(Path(c['adb']),c['serial'])
    if not ctrl.post_connection().wait().succeeded or not ctrl.set_screenshot_target_short_side(720): raise RuntimeError('ADB')
    task=Tasker()
    if not task.bind(res,ctrl): raise RuntimeError('Maa 绑定失败')
    (folder/'ready').touch()
    until=time.monotonic()+20
    while not (folder/'go').exists():
        if time.monotonic()>until: raise TimeoutError()
        time.sleep(.1)
    if not task.post_task(node).wait().succeeded or len(results)!=1: raise RuntimeError('单卡整理未确认')
    (folder/'result').write_text(results[0],encoding='utf8')
if __name__=='__main__': main()
