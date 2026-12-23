"""One ephemeral Codex or Antigravity CLI task per incident, with an on-demand screenshot tool."""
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


def _extract_agy_result(envelope, returncode, stderr_tail=""):
    if not isinstance(envelope, dict):
        raise RuntimeError(f"Antigravity 任务失败 ({returncode}) 输出不是有效 JSON")
    if returncode or envelope.get("status") != "SUCCESS":
        err = str(envelope.get("error") or stderr_tail or envelope.get("status") or "").strip()
        raise RuntimeError(f"Antigravity 任务失败 ({returncode}) {err[:420]}")
    result = envelope.get("structured_output")
    if result is None:
        raw_resp = envelope.get("response")
        if isinstance(raw_resp, str) and raw_resp.strip():
            result = json.loads(raw_resp)
    if not isinstance(result, dict) or result.get("action") not in ("done", "abort"):
        raise ValueError("无效的结束状态")
    return dict(result, screen_summary=result["reason"])


class RecoverySession:
    label = "AI"

    def __init__(self, exe, model, prompt, check, seconds, full_access=False):
        self.exe, self.model, self.prompt = exe, model, prompt
        self.full_access = bool(full_access)
        self.check, self.deadline = check, time.monotonic() + seconds
        self.proc = self.listener = self.pending = self.temp = self.stderr = self.stdout = None
        self.output = None
        self.final = False

    def start(self, payload, image):
        self.check()
        self.temp = tempfile.TemporaryDirectory(prefix="bbc-session-", ignore_cleanup_errors=True)
        self.output = Path(self.temp.name) / "result.json"
        self.stderr = tempfile.TemporaryFile()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(.2)
        self.token = secrets.token_hex(32)
        self._start_process(payload, image)

    def _start_process(self, payload, image):
        raise NotImplementedError

    def _stderr_errors(self):
        if not self.stderr:
            return []
        self.stderr.seek(max(0, self.stderr.tell() - 4096))
        lines = self.stderr.read().decode("utf8", "replace").splitlines()
        return [line for line in lines if "error" in line.lower() and self.token not in line]

    def _read_result(self):
        raise NotImplementedError

    def decide(self, payload, image, history):
        if self.final:
            raise ValueError(f"{self.label} 返回的最终状态未通过现场核验")
        if not self.proc:
            self.start(payload, image)
        if self.pending:
            update = {
                k: v for k, v in payload.items()
                if k not in ("recent_history", "detail", "unverified_notes", "trigger_event", "max_steps")
            }
            content = [dict(type="text", text=json.dumps(update, ensure_ascii=False))]
            if image:
                content.append(dict(
                    type="image",
                    mimeType="image/png",
                    data=base64.b64encode(image.read_bytes()).decode(),
                ))
            with self.pending as sock:
                sock.sendall(json.dumps(dict(content=content)).encode() + b"\n")
            self.pending = None
        while self.proc.poll() is None:
            self.check()
            if time.monotonic() >= self.deadline:
                raise TimeoutError(f"{self.label} 恢复超时")
            try:
                sock, _ = self.listener.accept()
            except socket.timeout:
                continue
            sock.settimeout(3)
            try:
                token, action = json.loads(sock.makefile("rb").readline(16384))
                if not secrets.compare_digest(token, self.token):
                    raise ValueError("错误会话")
                action.setdefault("screen_summary", action["reason"])
                action.setdefault("next_step", "")
                for key in ("x", "y", "x2", "y2", "duration_ms", "seconds"):
                    action.setdefault(key, None)
                self.pending = sock
                return action
            except Exception:
                sock.close()
                raise
        self.final = True
        return self._read_result()

    def close(self):
        for sock in (self.pending, self.listener):
            if sock:
                sock.close()
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for stream in (self.stdout, self.stderr):
            if stream:
                stream.close()
        if self.temp:
            self.temp.cleanup()


class CodexSession(RecoverySession):
    label = "Codex"

    def __init__(self, exe, model, prompt, check, seconds, full_access=False):
        super().__init__(exe, model, prompt, check, seconds, full_access)
        self.sandbox = "danger-full-access" if self.full_access else "read-only"

    def _start_process(self, payload, image):
        relay = [str(BASE / "recovery_mcp.py"), str(self.listener.getsockname()[1]), self.token]
        config = (
            "mcp_servers.bbc={command="
            + json.dumps(sys.executable, ensure_ascii=False)
            + ",args="
            + json.dumps(relay, ensure_ascii=False)
            + ',required=true,tool_timeout_sec=360,tools={game={approval_mode="approve"}}}'
        )
        cmd = [
            str(self.exe), "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
            "--sandbox", self.sandbox, "-c", 'approval_policy="never"', "-c", config,
            "-m", self.model, "--output-schema", str(BASE / "recovery-schema.json"), "-o", str(self.output),
        ]
        if image:
            cmd += ["-i", str(image)]
        env = {k: v for k, v in os.environ.items() if not k.startswith("CODEX_") or k == "CODEX_HOME"}
        self.proc = subprocess.Popen(
            cmd + ["-"],
            cwd=self.temp.name,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=self.stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with self.proc.stdin as stream:
            stream.write((self.prompt + "\n" + json.dumps(payload, ensure_ascii=False)).encode())

    def _read_result(self):
        if self.proc.returncode or not self.output.exists():
            errors = self._stderr_errors()
            raise RuntimeError(f"Codex 任务失败 ({self.proc.returncode}) " + (" ".join(errors[-2:]))[:420])
        result = json.loads(self.output.read_text(encoding="utf8"))
        if result["action"] not in ("done", "abort"):
            raise ValueError("无效的结束状态")
        return dict(result, screen_summary=result["reason"])


class AgySession(RecoverySession):
    label = "Antigravity"

    def _start_process(self, payload, image):
        temp_dir = Path(self.temp.name)
        mcp_dir = temp_dir / ".agents"
        mcp_dir.mkdir(parents=True, exist_ok=True)
        relay = [str(BASE / "recovery_mcp.py"), str(self.listener.getsockname()[1]), self.token]
        mcp_config = {
            "mcpServers": {
                "bbc": {
                    "command": sys.executable,
                    "args": relay,
                    "timeoutSeconds": 360,
                    "tools": {"game": {"eager": True}},
                }
            }
        }
        (mcp_dir / "mcp_config.json").write_text(
            json.dumps(mcp_config, ensure_ascii=False, indent=2),
            encoding="utf8",
        )
        settings = {
            "trustedWorkspaces": [self.temp.name],
            "permissions": {"allow": ["mcp(bbc/game)"]},
        }
        if not self.full_access:
            settings["toolPermission"] = "request-review"
        settings_path = temp_dir / "agy-settings.json"
        settings_path.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf8")

        prompt_text = self.prompt + "\n" + json.dumps(payload, ensure_ascii=False)
        if image:
            prompt_text += '\n请先调用 bbc MCP 的 game 工具（action="observe"）获取当前 1280×720 截图后再决策。'
        timeout_sec = max(1, int(self.deadline - time.monotonic()))
        cmd = [
            str(self.exe),
            "-p", prompt_text,
            "--output-format", "json",
            "--json-schema", str(BASE / "recovery-schema.json"),
            "--disable-slash-commands",
            "--print-timeout", f"{timeout_sec}s",
            "--settings", str(settings_path),
        ]
        if self.full_access:
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.append("--sandbox")
        if self.model:
            cmd += ["--model", self.model]

        self.stdout_path = temp_dir / "stdout.json"
        self.stdout = self.stdout_path.open("w+", encoding="utf8")
        self.proc = subprocess.Popen(
            cmd,
            cwd=self.temp.name,
            stdin=subprocess.DEVNULL,
            stdout=self.stdout,
            stderr=self.stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def _read_result(self):
        raw = ""
        if getattr(self, "stdout_path", None) and self.stdout_path.exists():
            raw = self.stdout_path.read_text(encoding="utf8", errors="replace").strip()
        errors = self._stderr_errors()
        stderr_tail = " ".join(errors[-2:])
        if not raw:
            raise RuntimeError(f"Antigravity 任务失败 ({self.proc.returncode}) {stderr_tail[:420]}")
        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Antigravity 任务输出无效 ({self.proc.returncode}) {exc}") from exc
        return _extract_agy_result(envelope, self.proc.returncode, stderr_tail)


def create_session(provider, exe, model, prompt, check, seconds, full_access=False):
    if provider == "codex":
        return CodexSession(exe, model, prompt, check, seconds, full_access)
    if provider == "agy":
        return AgySession(exe, model, prompt, check, seconds, full_access)
    raise ValueError(f"Unsupported AI provider: {provider!r}")
