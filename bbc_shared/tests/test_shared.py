"""Unit tests for bbc_shared pure-Python modules, overflow detectors, and zipapp bundling."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bbc_shared import adb_util, bbc_profile, bbc_tcp, cn_profile, overflow, paths, planner, viewport


class PathsTests(unittest.TestCase):
    def test_atomic_json_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "nested" / "data.json"
            payload = {"name": "测试", "values": [1, 2, 3]}
            paths.write_json(target, payload)
            self.assertEqual(paths.read_json(target), payload)
            target.write_bytes(b"\xef\xbb\xbf" + target.read_bytes())
            self.assertEqual(paths.read_json(target), payload)

    def test_find_maafgo_and_resource_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "assets" / "resource").mkdir(parents=True)
            (root / "resource").mkdir()
            child = root / "entry"
            child.mkdir()
            extra = root / "extra_res"
            extra.mkdir()

            self.assertEqual(paths.find_maafgo_root(child), root)
            isolated = Path(td) / "a" / "b"
            isolated.mkdir(parents=True)
            self.assertEqual(paths.find_maafgo_root(isolated), isolated)
            self.assertEqual(paths.find_resource_root(root, prefer_assets=True), root / "assets" / "resource")
            self.assertEqual(paths.find_resource_root(root, prefer_assets=False), root / "resource")
            self.assertEqual(paths.find_resource_root(root, explicit=extra), extra.resolve())
            empty_root = root / "empty"
            empty_root.mkdir()
            self.assertEqual(paths.find_resource_root(empty_root, extra_candidates=(extra,)), extra)

    def test_find_adb_bbc_and_servant_table(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bbc_dir = root / "BBchannel"
            exe_dir = bbc_dir / "dist" / "BBchannel64"
            adb_file = exe_dir / "airtest/core/android/static/adb/windows/adb.exe"
            adb_file.parent.mkdir(parents=True)
            adb_file.write_bytes(b"")
            bbc_exe = exe_dir / "BBchannel.exe"
            bbc_exe.write_bytes(b"")
            table = bbc_dir / "servant_info_CH.json"
            table.write_text("{}", encoding="utf-8")

            self.assertEqual(paths.find_adb_exe(bbc_dir=bbc_dir), adb_file)
            bad = root / "not_adb.txt"
            bad.write_bytes(b"")
            self.assertIsNone(paths.find_adb_exe([bad]))
            self.assertEqual(paths.find_bbc_exe(bbc_dir=bbc_dir), bbc_exe.resolve())
            self.assertEqual(paths.find_bbc_exe(bbc_exe=bbc_exe), bbc_exe.resolve())
            with self.assertRaises(ValueError):
                paths.find_bbc_exe()
            self.assertEqual(paths.find_servant_info_table([exe_dir]), table)
            with self.assertRaises(ValueError):
                paths.find_servant_info_table([root / "missing"])

    def test_load_asset_bytes(self):
        for key in ("overflow/full.png", "overflow/enter.png"):
            data = paths.load_asset_bytes(key)
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))


class AdbUtilTests(unittest.TestCase):
    def test_validate_local_endpoint(self):
        self.assertEqual(adb_util.validate_local_endpoint("127.0.0.1:16384"), "127.0.0.1:16384")
        self.assertEqual(adb_util.validate_local_endpoint("localhost:5555"), "localhost:5555")
        for bad in ("192.168.1.2:5555", "127.0.0.1:0", "127.0.0.1:70000", "emulator-5554", "127.0.0.1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adb_util.validate_local_endpoint(bad)

    def test_list_authorized_local_devices(self):
        stdout = (
            "List of devices attached\n"
            "127.0.0.1:16384\tdevice\n"
            "127.0.0.1:16384\tdevice\n"
            "127.0.0.1:16385\tunauthorized\n"
            "emulator-5554\tdevice\n"
            "localhost:5555\tdevice\n"
        ).encode("utf-8")
        with patch.object(adb_util.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=stdout)):
            self.assertEqual(
                adb_util.list_authorized_local_devices(Path("adb.exe")),
                ["127.0.0.1:16384", "localhost:5555"],
            )
        with patch.object(adb_util.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout=b"")):
            with self.assertRaises(ValueError):
                adb_util.list_authorized_local_devices(Path("adb.exe"))


class PlannerTests(unittest.TestCase):
    def test_flags_and_tea_mode(self):
        self.assertTrue(planner.parse_flag("开"))
        self.assertFalse(planner.parse_flag("关"))
        self.assertIsNone(planner.parse_flag("待定"))
        self.assertTrue(planner.parse_tea_mode("使用"))
        self.assertTrue(planner.parse_tea_mode("开"))
        self.assertFalse(planner.parse_tea_mode(""))
        self.assertFalse(planner.parse_tea_mode("关"))
        with self.assertRaises(ValueError):
            planner.parse_tea_mode("未知")

    def test_equip_support_and_normalize(self):
        self.assertEqual(planner.parse_equip_spec("迦勒底午餐时光 · 满破"), ("迦勒底午餐时光", True))
        self.assertEqual(planner.parse_equip_spec("迦勒底午餐时光•满破"), ("迦勒底午餐时光", True))
        self.assertEqual(planner.parse_equip_spec("无"), ("", False))
        self.assertTrue(planner.is_manual_normal_equip("其它五星"))
        self.assertTrue(planner.is_manual_normal_equip("其他五星 · 满破"))
        self.assertFalse(planner.is_manual_normal_equip("迦勒底午餐时光"))
        self.assertTrue(planner.is_support_name("助战"))
        self.assertTrue(planner.is_support_name("SUPPORT"))
        self.assertFalse(planner.is_support_name("红阎魔"))
        self.assertEqual(planner.normalize_name(" ＡＢＣ "), "ABC")

    def test_positive_int_and_bond_level(self):
        self.assertEqual(planner.parse_positive_int("123", "ID"), 123)
        with self.assertRaises(ValueError):
            planner.parse_positive_int("0", "ID")
        self.assertEqual(planner.parse_bond_level("Lv. 12", strict_prefix=True), 12)
        self.assertIsNone(planner.parse_bond_level("12级", strict_prefix=True))
        self.assertEqual(planner.parse_bond_level("12级", strict_prefix=False), 12)
        self.assertEqual(planner.parse_bond_level("lv10", strict_prefix=False), 10)
        self.assertIsNone(planner.parse_bond_level("16", strict_prefix=False))

    def test_decode_csv_bytes(self):
        sample = "起始局,从者\n1,红阎魔\n"
        self.assertEqual(planner.decode_csv_bytes(sample.encode("utf-8-sig")), (sample, "utf-8-sig"))
        self.assertEqual(planner.decode_csv_bytes(sample.encode("utf-16")), (sample, "utf-16"))
        self.assertEqual(planner.decode_csv_bytes(sample.encode("gb18030")), (sample, "gb18030"))


class BbcProfileTests(unittest.TestCase):
    def test_team_dict_and_single_page(self):
        valid = {"servant_0_name": "甲", "servant_1_name": "乙", "servant_2_name": "丙", "assistIdx": 1}
        bbc_profile.validate_bbc_team_dict(valid, "ok.json")
        with self.assertRaises(ValueError):
            bbc_profile.validate_bbc_team_dict({"team": {"onFieldSvts": []}}, "chaldea.json")
        with self.assertRaises(ValueError):
            bbc_profile.validate_bbc_team_dict({**valid, "assistIdx": 3}, "bad.json")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "settings.json"
            paths.write_json(p, {"page0": valid})
            self.assertEqual(bbc_profile.read_single_page(p), valid)
            paths.write_json(p, {"page0": valid, "page1": valid})
            with self.assertRaises(ValueError):
                bbc_profile.read_single_page(p)

    def test_sn_index_and_passive_third(self):
        by_sn = bbc_profile.index_servants_by_sn(
            {"主力": {"SN": "1001"}, "甲": {"SN": 2002}, "无效": {"SN": "abc"}, "跳过": "x"}
        )
        self.assertEqual(by_sn, {"1001": ["主力"], "2002": ["甲"]})
        page = {
            "server": "CH",
            "assistIdx": 1,
            "servant_0_name": "主力",
            "servant_1_name": "助战",
            "servant_2_name": "原占位",
            "round1_turns": 1,
            "round1_turn0_skill": [1, [6, 1], [11, 2]],
            "round1_turn0_np": [1],
        }
        self.assertEqual(bbc_profile.resolve_passive_third(page, by_sn, ["1001", "", "2002"]), "甲")
        with self.assertRaises(ValueError):
            bbc_profile.resolve_passive_third(page, by_sn, ["9999", "", "2002"])
        with self.assertRaises(ValueError):
            bbc_profile.validate_passive_third({**page, "round1_turn0_np": [3]})

    def test_solo_and_equipment_page(self):
        page = {
            "server": "CH",
            "assistIdx": 0,
            "servant_0_name": "助战",
            "servant_1_name": "主力",
            "servant_2_name": "占位",
            "round1_turns": 1,
            "round1_turn0_skill": [4, [11, 2]],
            "round1_turn0_np": [2],
        }
        self.assertEqual(bbc_profile.carry_slot(page, "support"), 1)
        self.assertEqual(bbc_profile.carry_slot(page, "2"), 2)
        rewritten = bbc_profile.solo_page(page, {"2": ["主力"], "3": ["挂件"]}, ["", "2", "3"], "2")
        self.assertEqual(rewritten["servant_2_name"], "挂件")
        eq = bbc_profile.equipment_page(page, "迦勒底午餐时光", "迦勒底午茶时光")
        self.assertEqual(eq["assistMode"], "冠位助战仅礼装")
        self.assertEqual(eq["assistEquip"], [["迦勒底午餐时光"], None, ["迦勒底午茶时光"]])
        with self.assertRaises(ValueError):
            bbc_profile.equipment_page(page, "其它五星")

    def test_complete_message_matching(self):
        self.assertTrue(bbc_profile.is_bbc_complete_message("页面1任务结束！已完成设定次数刷本任务！", allow_script=False))
        self.assertFalse(bbc_profile.is_bbc_complete_message("页面1任务结束！已完成设定次数脚本任务！", allow_script=False))
        self.assertTrue(bbc_profile.is_bbc_complete_message("页面1任务结束！ 已完成设定次数脚本任务！", allow_script=True))
        self.assertFalse(bbc_profile.is_bbc_complete_message("发生异常", allow_script=True))


class OverflowTests(unittest.TestCase):
    def test_boxes_match_burn_ui_boxes_json(self):
        boxes = json.loads((REPO_ROOT / "BBC-Watch" / "burn_ui" / "boxes.json").read_text(encoding="utf-8"))
        for key, rect in overflow.OVERFLOW_BOXES.items():
            self.assertEqual(tuple(boxes[key]), rect)

    def test_pil_and_bgr_agree(self):
        from PIL import Image
        import cv2
        import numpy as np

        def make_pil(*keys):
            im = Image.new("RGB", (1280, 720))
            for key in keys:
                im.paste(overflow.overflow_template_pil(key), overflow.OVERFLOW_BOXES[key])
            return im

        for keys, expected in [((), False), (("full",), False), (("enter",), False), (("full", "enter"), True)]:
            pil_im = make_pil(*keys)
            bgr_im = cv2.cvtColor(np.asarray(pil_im), cv2.COLOR_RGB2BGR)
            with self.subTest(keys=keys):
                self.assertEqual(overflow.is_overflow_pil(pil_im), expected)
                self.assertEqual(overflow.is_overflow_bgr(bgr_im), expected)

    def test_zipapp_bundling_loads_shared_modules_and_assets(self):
        sys.path.insert(0, str(REPO_ROOT / "BBC-Watch" / "build_src"))
        try:
            import bundle as watch_bundle
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as td:
            stub = Path(td) / "stub.exe"
            stub.write_bytes(b"")
            out = Path(td) / "watch-test.zip"
            watch_bundle.bundle(str(stub), str(out))
            code = (
                "import sys; "
                f"sys.path.insert(0, {str(out)!r}); "
                "import gui_app, gui.report, config_store; "
                "assert b'BBC-Watch' in config_store.asset('gui/panel.html'); "
                "assert config_store.asset('gui/native/webview.dll').startswith(b'MZ'); "
                "import bbc_shared.paths, bbc_shared.planner, bbc_shared.bbc_profile, bbc_shared.bbc_tcp, bbc_shared.overflow, bbc_shared.viewport, bbc_shared.cn_profile; "
                "a = bbc_shared.overflow.overflow_template_bytes('full'); "
                "b = bbc_shared.overflow.overflow_template_bytes('enter'); "
                "assert a.startswith(b'\\x89PNG') and b.startswith(b'\\x89PNG'), 'bad png'; "
                "assert 'title' in bbc_shared.cn_profile.data(), 'missing cn signatures'"
            )
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)


class ViewportTests(unittest.TestCase):
    def test_passthrough_and_border_crop_bgr_and_pil(self):
        import numpy as np
        from PIL import Image

        rng = np.random.default_rng(7)
        game = rng.integers(50, 220, (720, 1280, 3), dtype=np.uint8)
        self.assertEqual(viewport.infer_viewport(game), viewport.Viewport(0, 0, 1280, 720))
        self.assertEqual(viewport.infer_viewport_pil(Image.fromarray(game)), viewport.Viewport(0, 0, 1280, 720))

        for bar_bgr in ((0, 0, 0), (140, 40, 20)):
            canvas = np.full((720, 1600, 3), bar_bgr, dtype=np.uint8)
            canvas[:, 160:1440] = game
            vp_bgr = viewport.infer_viewport(canvas)
            self.assertEqual(vp_bgr, viewport.Viewport(160, 0, 1280, 720))
            pil_rgb = Image.fromarray(canvas[:, :, ::-1])
            vp_pil = viewport.infer_viewport_pil(pil_rgb)
            self.assertEqual(vp_pil, viewport.Viewport(160, 0, 1280, 720))
            self.assertEqual(vp_pil.map_point(100, 200, 1280, 720), (260, 200))
            self.assertEqual(vp_pil.crop_pil(pil_rgb, (1280, 720)).size, (1280, 720))

    def test_blank_frame_detection(self):
        from PIL import Image

        blank = Image.new("RGB", (1280, 720), (20, 20, 20))
        self.assertTrue(viewport.is_blank_pil(blank))
        with self.assertRaises(viewport.BlankFrame):
            viewport.infer_viewport_pil(blank)


class CnProfileTests(unittest.TestCase):
    def test_signatures_and_blank_frame(self):
        import numpy as np
        from PIL import Image

        sig = cn_profile.data()
        for key in ("title", "left", "middle", "right", "apply", "team", "edit", "support_heading"):
            self.assertIn(key, sig)
        blank_pil = Image.new("RGB", (1280, 720), (0, 0, 0))
        self.assertEqual(cn_profile.identify_pil(blank_pil), "切页/纯色过渡帧")
        blank_bgr = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertFalse(cn_profile.is_grand(blank_bgr))
        self.assertFalse(cn_profile.is_confirm(blank_bgr))
        self.assertFalse(cn_profile.is_support(blank_bgr))


class BbcTcpTests(unittest.TestCase):
    def test_request_framing_error_and_eof(self):
        import socket
        import struct
        import threading

        with socket.socket() as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen()
            host, port = srv.getsockname()

            def serve(payload_bytes, fragmented=False):
                with srv.accept()[0] as conn:
                    f = conn.makefile("rb")
                    sz = struct.unpack(">I", f.read(4))[0]
                    _ = json.loads(f.read(sz))
                    if fragmented:
                        for b in struct.pack(">I", len(payload_bytes)) + payload_bytes:
                            conn.sendall(bytes([b]))
                    else:
                        conn.sendall(payload_bytes)

            ok = json.dumps({"success": True, "ready": True}).encode("utf-8")
            t = threading.Thread(target=serve, args=(ok, True), daemon=True)
            t.start()
            self.assertTrue(bbc_tcp.request(host, port, "get_status")["ready"])
            t.join(2)

            bad = json.dumps({"success": False, "error": "boom"}).encode("utf-8")
            t = threading.Thread(target=serve, args=(bad, True), daemon=True)
            t.start()
            with self.assertRaises(bbc_tcp.BBCError):
                bbc_tcp.request(host, port, "get_status")
            t.join(2)

            t = threading.Thread(target=serve, args=(b"\x00\x00", False), daemon=True)
            t.start()
            with self.assertRaises(bbc_tcp.BBCError):
                bbc_tcp.request(host, port, "get_status")
            t.join(2)

    def test_probe_closed(self):
        import socket

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.assertIsNone(bbc_tcp.probe("127.0.0.1", port, timeout=0.2))

    def test_classify_popups_priority(self):
        disclaimer = {"id": "1", "title": "免责声明！", "message": "xxx", "type": "showinfo"}
        ok_stop = {"id": "2", "title": "脚本停止！", "message": "页面0任务结束！\n已完成设定次数刷本任务！", "type": "showwarning"}
        ok_script = {"id": "3", "title": "脚本停止！", "message": "页面0任务结束！\n已完成设定次数脚本任务！", "type": "showinfo"}
        bad_stop = {"id": "4", "title": "脚本停止！", "message": "疑似游戏已闪退", "type": "showwarning"}
        disc = {"id": "5", "title": "脚本停止！", "message": "页面0未连接游戏设备，请先连接！", "type": "showwarning"}
        ask = {"id": "6", "title": "确认", "message": "是否继续？", "type": "askyesno"}
        other = {"id": "7", "title": "提示", "message": "未知弹窗", "type": "showinfo"}
        cfg_err = {"id": "8", "title": "队伍配置错误！", "message": "空位", "type": "showwarning"}

        self.assertEqual(bbc_tcp.classify_popups([]), ("", ""))
        self.assertEqual(bbc_tcp.classify_popups([disclaimer]), ("", ""))
        self.assertEqual(bbc_tcp.classify_popups([disclaimer, ok_stop])[0], "complete")
        self.assertEqual(bbc_tcp.classify_popups([ok_script])[0], "complete")
        self.assertEqual(bbc_tcp.classify_popups([bad_stop])[0], "halt")
        self.assertEqual(bbc_tcp.classify_popups([cfg_err])[0], "halt")
        self.assertEqual(bbc_tcp.classify_popups([disc, bad_stop])[0], "disconnected")
        self.assertEqual(bbc_tcp.classify_popups([ask, disc, ok_stop])[0], "dialog")
        self.assertEqual(bbc_tcp.classify_popups([other])[0], "dialog")


if __name__ == "__main__":
    unittest.main()
