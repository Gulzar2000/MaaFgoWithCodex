"""Stdlib-only local ADB endpoint validation and device listing."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path


def validate_local_endpoint(serial: str) -> str:
    """Validate that serial is an explicit local TCP endpoint (ip:port)."""
    if (
        not re.fullmatch(r"(127\.0\.0\.1|localhost):[0-9]{1,5}", serial)
        or not 1 <= int(serial.rsplit(":", 1)[1]) <= 65535
    ):
        raise ValueError("请填写 MuMu 本机 ADB 地址，例如 127.0.0.1 加英文冒号和实例端口。")
    return serial


def list_authorized_local_devices(adb_exe: Path) -> list[str]:
    """Return deduplicated authorized local TCP devices from `adb devices`."""
    result = subprocess.run(
        [str(adb_exe), "devices"],
        capture_output=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise ValueError("无法列出设备，请确认 ADB 可用。")
    devices: list[str] = []
    for row in result.stdout.decode("utf8", "replace").splitlines():
        items = row.split()
        if len(items) < 2 or items[1] != "device":
            continue
        try:
            address = validate_local_endpoint(items[0])
        except ValueError:
            continue
        if address not in devices:
            devices.append(address)
    return devices
