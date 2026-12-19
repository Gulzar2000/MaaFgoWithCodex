"""Stdlib-only JSON, atomic write, asset loading, and path discovery helpers."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ADB_NAMES = frozenset(("adb", "adb.exe", "adb_server.exe", "mumuadb.exe"))


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic_write(path, data: bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=str(path.parent), prefix="fgo-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def write_json(path, obj):
    atomic_write(
        path,
        (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"),
    )


def load_asset_bytes(rel_path: str) -> bytes:
    rel = rel_path.replace("\\", "/").lstrip("/")
    if getattr(sys, "frozen", False):
        return (Path(sys._MEIPASS) / "bbc_shared" / "assets" / rel).read_bytes()
    archive = Path(getattr(globals().get("__loader__"), "archive", "") or "")
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            return z.read(f"bbc_shared/assets/{rel}")
    return (Path(__file__).resolve().parent / "assets" / rel).read_bytes()


def find_maafgo_root(start: Path) -> Path:
    start = Path(start)
    for root in (start, start.parent):
        if (root / "resource").is_dir() or (root / "assets/resource").is_dir():
            return root
    return start


def find_resource_root(
    root: Path,
    explicit: str | Path = "",
    extra_candidates=(),
    prefer_assets: bool = False,
) -> Path:
    if explicit:
        return Path(explicit).resolve()
    root = Path(root)
    primary = (root / "assets/resource", root / "resource") if prefer_assets else (root / "resource", root / "assets/resource")
    for candidate in (*primary, *(Path(p) for p in extra_candidates)):
        if candidate.is_dir():
            return candidate
    return primary[-1]


def find_adb_exe(candidates=(), root=None, bbc_dir=None) -> Path | None:
    paths = [Path(p) for p in candidates if p]
    if root:
        root_path = Path(root)
        paths.extend((root_path / "adb.exe", root_path / "platform-tools/adb.exe"))
    if bbc_dir:
        bbc_path = Path(bbc_dir)
        paths.append(bbc_path / "adb.exe")
        for variant in ("BBchannel64", "BBchannel"):
            paths.append(bbc_path / "dist" / variant / "airtest/core/android/static/adb/windows/adb.exe")
    return next((p for p in paths if p.name.lower() in ADB_NAMES and p.is_file()), None)


def find_bbc_exe(bbc_dir="", bbc_exe="") -> Path:
    if bbc_exe:
        path = Path(bbc_exe)
        if path.is_file() and path.suffix.lower() == ".exe":
            return path.resolve()
        raise ValueError("所选 BBC 启动程序无效。")
    if not bbc_dir:
        raise ValueError("请先选择 BBC 目录，或手动打开 BBC。")
    root = Path(bbc_dir)
    for parent in (root, root / "dist/BBchannel64", root / "dist/BBchannel"):
        for name in ("BBchannel64.exe", "BBchannel.exe"):
            if (parent / name).is_file():
                return (parent / name).resolve()
    raise ValueError("没有在 BBC 目录内找到启动程序，请直接选择 BBC 的 exe。")


def find_servant_info_table(roots) -> Path:
    for item in roots:
        if not item:
            continue
        root = Path(item)
        for d in (root, *root.parents[:2]):
            f = d / "servant_info_CH.json"
            if f.is_file():
                return f
    raise ValueError("请在 BBC 目录选择含 servant_info_CH.json 的文件夹。")
