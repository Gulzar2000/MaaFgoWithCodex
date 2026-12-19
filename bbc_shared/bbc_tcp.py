"""Stdlib-only BBchannel local TCP client and popup classifier."""
from __future__ import annotations

import json
import socket
import struct

from .bbc_profile import is_bbc_complete_message

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 25001

_HALT_TITLES = (
    "队伍配置错误",
    "助战排序不符合",
    "自动关机中",
    "自动连接失败",
    "其他任务运行中",
)


class BBCError(RuntimeError):
    """Error returned by or raised when communicating with BBchannel TCP server."""


def read_exact(sock: socket.socket, n: int) -> bytes:
    """Read exactly n bytes from sock or raise BBCError on premature EOF."""
    chunks = bytearray()
    while len(chunks) < n:
        data = sock.recv(n - len(chunks))
        if not data:
            raise BBCError("BBC 在回包时断开，不能确定上条命令是否已执行。")
        chunks.extend(data)
    return bytes(chunks)


def request(
    host: str,
    port: int,
    cmd: str,
    args: dict | None = None,
    timeout: float = 6.0,
) -> dict:
    """Send one length-prefixed JSON command to BBchannel TCP server."""
    wire = json.dumps(
        {"cmd": cmd, "args": args or {}},
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    if not 0 < len(wire) <= 65535:
        raise BBCError("BBC 请求长度越界。")
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(struct.pack(">I", len(wire)) + wire)
        size = struct.unpack(">I", read_exact(sock, 4))[0]
        if not 0 < size <= 4_194_304:
            raise BBCError("响应长度异常。请检查 BBC 端口。")
        response = json.loads(read_exact(sock, size).decode("utf-8"))
    if not isinstance(response, dict) or response.get("success") is not True:
        reason = (
            response.get("error", "未返回成功标记")
            if isinstance(response, dict)
            else "响应格式有误"
        )
        raise BBCError(f"BBC {cmd} 失败。{reason}")
    return response


def probe(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout: float = 0.35,
) -> dict | None:
    """Read-only probe for a listening BBchannel TCP server."""
    try:
        return request(host, port, "get_status", {}, timeout=timeout)
    except (OSError, BBCError):
        return None


def classify_popups(popups) -> tuple[str, str]:
    """Classify BBC popup list into (state, message) ignoring disclaimer popups."""
    if not popups:
        return "", ""
    ask_msgs: list[str] = []
    disconnected_msgs: list[str] = []
    halt_msgs: list[str] = []
    complete_msgs: list[str] = []
    other_msgs: list[str] = []
    for p in popups:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title", "")).strip()
        message = str(p.get("message", "")).strip()
        ptype = str(p.get("type", "")).strip()
        if "免责声明" in title:
            continue
        combined = f"{title} {message}".strip()
        if ptype.startswith("ask"):
            ask_msgs.append(combined)
        elif "未连接游戏设备" in combined:
            disconnected_msgs.append(combined)
        elif (
            ptype == "showerror"
            or ("脚本停止" in title and not is_bbc_complete_message(message, allow_script=True))
            or any(k in title for k in _HALT_TITLES)
        ):
            halt_msgs.append(combined)
        elif "脚本停止" in title and is_bbc_complete_message(message, allow_script=True):
            complete_msgs.append(message)
        else:
            other_msgs.append(combined)
    if ask_msgs:
        return "dialog", " | ".join(ask_msgs)
    if disconnected_msgs:
        return "disconnected", " | ".join(disconnected_msgs)
    if halt_msgs:
        return "halt", " | ".join(halt_msgs)
    if complete_msgs:
        return "complete", complete_msgs[-1]
    if other_msgs:
        return "dialog", " | ".join(other_msgs)
    return "", ""


def run_times(status):
    raw = (status.get('battle_settings') or {}).get('run_times')
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def checked_popups(call):
    popups = call("get_popups").get("popups")
    if not isinstance(popups, list) or not all(isinstance(value, dict) for value in popups):
        raise BBCError("BBC 弹窗格式无效。")
    return popups


def set_verified_count(call, count):
    if type(count) is not int or not 1 <= count <= 999:
        raise BBCError("BBC 每段次数要求 1 至 999。")
    call("set_run_times", times=count)
    actual = run_times(call("get_status"))
    if actual != count:
        raise BBCError(f"次数回读不一致，禁止启动：预期 {count}，实际 {actual}")
