"""One ephemeral Codex task per incident, with an on-demand screenshot tool."""
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parent


class CodexSession:
    def __init__(self, exe, model, prompt, check, seconds, full_access=False):
        self.sandbox = "danger-full-access" if full_access else "read-only"
        self.exe, self.model, self.prompt = exe, model, prompt
        self.check, self.deadline = check, time.monotonic()+seconds
        self.proc = self.listener = self.pending = self.temp = self.stderr = None
        self.final = False

    def start(self, payload, image):
        self.check()
        self.temp = tempfile.TemporaryDirectory(prefix="bbc-session-",ignore_cleanup_errors=True)
        self.output = Path(self.temp.name)/"result.json"
        self.stderr = tempfile.TemporaryFile()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(.2)
        self.token = secrets.token_hex(32)
        relay = [str(BASE/"recovery_mcp.py"),str(self.listener.getsockname()[1]),self.token]
        config = "mcp_servers.bbc={command="+json.dumps(sys.executable,ensure_ascii=False)+",args="+json.dumps(relay,ensure_ascii=False)+",required=true,tool_timeout_sec=360,tools={game={approval_mode=\"approve\"}}}"
        cmd = [str(self.exe),"exec","--ephemeral","--ignore-user-config","--skip-git-repo-check",
               "--sandbox",self.sandbox,"-c",'approval_policy="never"',"-c",config,
               "-m",self.model,"--output-schema",str(BASE/"recovery-schema.json"),"-o",str(self.output)]
        if image:
            cmd += ["-i",str(image)]
        env = {k:v for k,v in os.environ.items() if not k.startswith("CODEX_") or k=="CODEX_HOME"}
        self.proc = subprocess.Popen(cmd+["-"], cwd=self.temp.name, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=self.stderr, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        with self.proc.stdin as stream:
            stream.write((self.prompt+"\n"+json.dumps(payload,ensure_ascii=False)).encode())

    def decide(self, payload, image, history):
        if self.final:
            raise ValueError("Codex 返回的最终状态未通过现场核验")
        if not self.proc:
            self.start(payload,image)
        if self.pending:
            update = {k:v for k,v in payload.items() if k not in
                      ("recent_history","detail","unverified_notes","trigger_event","max_steps")}
            content = [dict(type="text",text=json.dumps(update,ensure_ascii=False))]
            if image:
                content.append(dict(type="image",mimeType="image/png",data=base64.b64encode(image.read_bytes()).decode()))
            with self.pending as sock:
                sock.sendall(json.dumps(dict(content=content)).encode()+b"\n")
            self.pending = None
        while self.proc.poll() is None:
            self.check()
            if time.monotonic()>=self.deadline:
                raise TimeoutError("Codex 恢复超时")
            try:
                sock,_ = self.listener.accept()
            except socket.timeout:
                continue
            sock.settimeout(3)
            try:
                token, action = json.loads(sock.makefile("rb").readline(16384))
                if not secrets.compare_digest(token,self.token):
                    raise ValueError("错误会话")
                action.setdefault("screen_summary",action["reason"])
                action.setdefault("next_step","")
                for key in ("x","y","x2","y2","duration_ms","seconds"):
                    action.setdefault(key,None)
                self.pending = sock
                return action
            except Exception:
                sock.close()
                raise
        self.final = True
        if self.proc.returncode or not self.output.exists():
            self.stderr.seek(max(0,self.stderr.tell()-4096))
            lines = self.stderr.read().decode("utf8","replace").splitlines()
            errors = [line for line in lines if "error" in line.lower() and self.token not in line]
            raise RuntimeError(f"Codex 任务失败 ({self.proc.returncode}) "+(" ".join(errors[-2:]))[:420])
        result = json.loads(self.output.read_text(encoding="utf8"))
        if result["action"] not in ("done","abort"):
            raise ValueError("无效的结束状态")
        return dict(result,screen_summary=result["reason"])

    def close(self):
        for sock in (self.pending,self.listener):
            if sock:
                sock.close()
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        if self.stderr:
            self.stderr.close()
        if self.temp:
            self.temp.cleanup()
