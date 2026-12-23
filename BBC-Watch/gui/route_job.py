"""Typed desktop requests for the same rotation.py chain used by the shell."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from config_store import DATA, HOME, ZIPPED, FROZEN, resolve_csv
from bbc_shared.adb_util import validate_local_endpoint


def routes():
    folder = HOME / "routes"
    return sorted(p.name for p in folder.glob("*") if p.is_dir() and re.fullmatch(r"[\w-]{1,48}", p.name))


def prepare(c, options):
    if FROZEN or ZIPPED:
        raise ValueError("路线轮换需要本地运行环境，请使用源码目录的 01_启动.bat。")
    import rotation
    if not isinstance(options, dict):
        raise ValueError("缺少路线选项。")
    def number(key, low, high):
        value = options.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} 超出范围 {low}～{high}")
        return value
    def flag(key):
        value = options.get(key, False)
        if type(value) is not bool:
            raise ValueError(f"{key} 需要布尔值。")
        return value
    source = resolve_csv(c)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    batches = rotation.plan(source)
    first = number("first", 1, len(batches))
    last = number("last", first+1, len(batches))
    dream = number("dream", 0, 999)
    count = number("count", 0, 999) or None
    fruit = number("fruit", 0, 999)
    kind = options.get("kind")
    mode = options.get("mode")
    name = options.get("route")
    if kind not in ("blue","copper") or mode not in ("auto","tcp","gui"):
        raise ValueError("无效的补体或连接设置。")
    if name and name not in routes():
        raise ValueError("请选择已录制的路线。")
    if c["host"] not in ("127.0.0.1","localhost","::1"):
        raise ValueError("只支持本机 BBC。")
    serial = c["serial"].strip()
    if serial:
        validate_local_endpoint(serial)
    flex, resume, sell, ai = map(flag, ("flex","resume","sell","ai"))
    if resume and dream:
        raise ValueError("续接战利品时梦火预算必须为零。")
    steps = rotation.rehearse(batches, first, last, dream, flex, count)
    if resume and (len(steps)<2 or len(steps[0]["batches"])!=1):
        raise ValueError("不能跳过已合并的起始段。请核对记录，选择单批续接。")
    history = rotation.plan_directory(batches)/"history.jsonl"
    recent = history.read_text(encoding="utf8").splitlines()[-1:] if history.exists() else []
    args = ["chain","--csv",str(source),"--batch",str(first),"--through",str(last),
            "--route",name or "", "--dream-budget",str(dream),"--bbc-mode",mode,
            "--bbc-host",c["host"],"--bbc-port",str(c["port"])]
    if ai:
        args.extend(["--ai-provider",c["ai_provider"]])
        if c["ai_full_access"]: args.append("--ai-full-access")
        args.extend(["--ai-budget",str(c["ai_budget"]),"--quest="+(c["ai_quest"].strip() or name or "")])
    if count: args.extend(["--count",str(count)])
    if fruit: args.extend(["--"+kind+"-budget",str(fruit)])
    for enabled, option in ((flex,"--flex-third"),(resume,"--resume-loot"),
                            (sell,"--sell-unlocked"),(ai,"--ai-recover")):
        if enabled: args.append(option)
    identity = hashlib.sha256(json.dumps([args,serial,digest,recent,c["bbc_dir"]]).encode())
    if name:
        for path in sorted((HOME/"routes"/name).glob("*.png")):
            identity.update(path.name.encode())
            identity.update(path.read_bytes())
    if hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
        raise ValueError("排班发生变化，请重新预览。")
    return dict(token=identity.hexdigest(),args=args,steps=steps,history=recent,
                file=str(source),digest=digest,total=sum(x["count"] for x in steps[int(resume):]),
                sample=source.resolve()==(HOME/"data/example.csv").resolve() or
                digest==hashlib.sha256((HOME/"data/example.csv").read_bytes()).hexdigest())


def authorize(c, options, job, request):
    if not options.get("route") or not c["serial"].strip() or job["sample"]:
        raise ValueError("实机需要个人 CSV、设备地址、已录制路线。示例只能预览。")
    if request.get("ack")!=job["token"]:
        raise ValueError("计划、设备、路线或历史有变化，重新预览后再运行。")
    if options.get("sell") and request.get("burn_ack")!="变还全部未锁定卡牌":
        raise ValueError("未明确确认全量变还。")
    if job["history"] and json.loads(job["history"][0])[4] != "complete":
        raise ValueError("上次记录尚未确认完成，请先人工核对历史和剩余局数。")


def run(c, job, cancel, log):
    # 独立进程隔离 Win32 句柄、环境变量和 MaaFramework。只接受 prepare 构造的参数。
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        stop=Path(tmp)/"stop"
        env=dict(os.environ, BBC_ADB_SERIAL=c["serial"].strip(), BBC_WATCH_STOP_FILE=str(stop),
                 BBC_WATCH_CSV_SHA256=job["digest"], BBC_WATCH_HISTORY=json.dumps(job["history"]),
                 PYTHONIOENCODING="utf-8")
        if c["bbc_dir"]: env["BBC_HOME"]=c["bbc_dir"]
        cmd=[sys.executable,"-B","-u","-X","utf8",str(HOME/"rotation.py"),*job["args"]]
        if cancel.is_set(): return
        with subprocess.Popen(cmd, env=env, cwd=HOME, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf8", errors="replace",
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
            def drain():
                for line in proc.stdout:
                    log(line.rstrip())
            reader=threading.Thread(target=drain,daemon=True)
            reader.start()
            try:
                proc.stdin.write("CHAIN\n")
                proc.stdin.close()
            except BrokenPipeError:
                pass
            while proc.poll() is None:
                if cancel.wait(.25):
                    stop.touch()
                    break
            code=proc.wait()
            reader.join()
        if code: raise RuntimeError(f"路线任务已中止（{code}），核对 BBC 和历史后再操作。")
        log("路线轮换已完成。")
