"""Offline integration tests. No real device, BBC call or personal progress."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

import config_store
import gui_app
from gui import route_job
import rotation
import scheduler


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.csv=self.root/"轮换.csv"
        self.csv.write_bytes((config_store.HOME/"data/example.csv").read_bytes()+b"\n")
        self.c=dict(config_store.defaults(),csv=str(self.csv),serial="127.0.0.1:16384")
        self.params=dict(route="test7",kind="blue",mode="auto",first=1,last=2,
                         count=0,dream=0,fruit=0,flex=False,ai=False,resume=False,sell=False)
        for context in (patch.object(rotation,"BASE",self.root),patch.object(route_job,"routes",return_value=["test7"]),
                        patch.object(gui_app,"DATA",self.root),patch.object(gui_app,"progress",return_value={})):
            context.start()
            self.addCleanup(context.stop)

    def test_preview_matches_cli(self):
        job=route_job.prepare(self.c,self.params)
        self.assertEqual(job["steps"],rotation.rehearse(rotation.plan(self.csv)))
        self.assertEqual(job["total"],2)
        self.assertNotIn("--sell-unlocked",job["args"])
        self.assertNotIn("--ai-recover",job["args"])

    def test_route_ai_settings_confirmed(self):
        self.c.update(ai_full_access=True,ai_quest="树 A VII",ai_budget=4)
        basic=route_job.prepare(self.c,self.params)
        self.assertNotIn("--ai-full-access",basic["args"])
        self.params["ai"]=True
        job=route_job.prepare(self.c,self.params)
        self.assertIn("--ai-full-access",job["args"])
        self.assertIn("--quest=树 A VII",job["args"])
        self.assertEqual(job["args"][job["args"].index("--ai-budget")+1],"4")
        self.c["ai_full_access"]=False
        self.assertNotEqual(job["token"],route_job.prepare(self.c,self.params)["token"])

    def test_extra_column_is_not_silently_discarded(self):
        text=self.csv.read_text(encoding="utf-8-sig").splitlines()
        text[1]+=",unexpected"
        self.csv.write_text("\n".join(text),encoding="utf8")
        with self.assertRaisesRegex(ValueError,"列"):
            rotation.plan(self.csv)

    def test_no_implicit_burn(self):
        self.params.update(sell=True)
        job=route_job.prepare(self.c,self.params)
        with self.assertRaisesRegex(ValueError,"变还"):
            route_job.authorize(self.c,self.params,job,dict(ack=job["token"],allow_sale=True))
        self.assertIn("--sell-unlocked",job["args"])

    def test_bad_parameters(self):
        for opts in (dict(route="../test"),dict(fruit=True),dict(dream=-1),dict(last=3),
                     dict(mode="custom"),dict(sell="yes"),dict(resume=True,dream=1)):
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                route_job.prepare(self.c,dict(self.params,**opts))

    def test_example_blocked(self):
        self.c["csv"]=str(config_store.HOME/"data/example.csv")
        job=route_job.prepare(self.c,self.params)
        with self.assertRaisesRegex(ValueError,"示例"):
            route_job.authorize(self.c,self.params,job,dict(ack=job["token"]))

    def test_pending_blocks_route(self):
        history=rotation.plan_directory(rotation.plan(self.csv))/"history.jsonl"
        history.parent.mkdir(parents=True)
        history.write_text(json.dumps(["time","test7",1,1,"pending"]),encoding="utf8")
        job=route_job.prepare(self.c,self.params)
        with self.assertRaisesRegex(ValueError,"上次"):
            route_job.authorize(self.c,self.params,job,dict(ack=job["token"]))

    def test_route_confirmation_bound_to_preview(self):
        app=gui_app.App()
        req=dict(c=self.c,options=self.params)
        token=app.handle(dict(req,op="route_preview"))["token"]
        self.params.update(fruit=2)
        with patch.object(gui_app.threading,"Thread") as worker:
            with self.assertRaisesRegex(ValueError,"预览"):
                app.handle(dict(req,op="route_start",ack=token))
            worker.assert_not_called()

    @patch("live_log._launch", new=lambda: (lambda data: None, lambda: None))
    def test_route_gui_request_executes_cli_plan_and_records_history(self):
        import bbc,observer,route,sys,os
        job=route_job.prepare(self.c,self.params)
        route_job.authorize(self.c,self.params,job,dict(ack=job["token"]))
        with (patch.object(sys,"argv",["rotation.py",*job["args"]]),
              patch.dict(os.environ,BBC_WATCH_CSV_SHA256=job["digest"],BBC_WATCH_HISTORY="[]"),
              patch.object(scheduler,"progress",return_value={}),
              patch.object(rotation.items,"set_fire"),patch.object(rotation.subprocess,"run"),
              patch.object(bbc,"lock"),patch.object(bbc,"state",return_value=("idle","",42)),
              patch.object(observer,"foreground",return_value=True),
              patch.object(route,"load"),patch.object(route,'return_to_support'),patch.object(route,"advance") as advance,
              patch.object(bbc,"execute",return_value=0) as control,
              patch("builtins.input",return_value="CHAIN"),redirect_stdout(StringIO())):
            rotation.main()
            self.assertEqual([call.args for call in control.call_args_list],
                             [("run",1,43200),("dismiss",),("run",1,43200)])
            advance.assert_called_once()
            with self.assertRaisesRegex(RuntimeError,"执行记录"):
                rotation.main()
            self.assertEqual(control.call_count,3)
        updated=route_job.prepare(self.c,self.params)
        self.assertNotEqual(job["token"],updated["token"])
        self.assertEqual(json.loads(updated["history"][0])[1:],["test7",2,1,"complete"])

    def test_shared_dispatch_does_not_skip_on_retry(self):
        calls=[]
        decisions=iter([scheduler.Step.REENTER,scheduler.Step.NEXT,scheduler.Step.PAUSE])
        def run(idx,step):
            calls.append(idx)
            return next(decisions)
        scheduler.dispatch([1,2,3],0,run,lambda:None)
        self.assertEqual(calls,[0,0,1])

    def test_cli_schedule_preview(self):
        buf=StringIO()
        with patch("config_store.load",return_value=self.c),redirect_stdout(buf):
            scheduler.command_line(["preview","--csv",str(config_store.HOME/"samples/demo.csv")])
        self.assertEqual(json.loads(buf.getvalue())["total"],6)

    def test_same_schedule_progress_for_gui_and_cli(self):
        state=Mock(return_value={"phase":"audit"})
        with patch.object(scheduler,"progress",state),patch.object(gui_app,"progress",state):
            buf=StringIO()
            with redirect_stdout(buf): scheduler.command_line(["status"])
            self.assertEqual(json.loads(buf.getvalue()),gui_app.App().status()["progress"])

    def test_lock_released_on_error(self):
        import bbc
        engine=scheduler.Engine(self.c,Mock())
        with patch.object(bbc,"lock",return_value=10),patch.object(bbc,"k") as kernel, \
             patch.object(engine,"_live",side_effect=ValueError("stop")):
            with self.assertRaises(ValueError): engine.live()
            kernel.CloseHandle.assert_called_once()
