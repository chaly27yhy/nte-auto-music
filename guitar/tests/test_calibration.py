"""测试客户区坐标、保存恢复及 Tk 校准流程。鼠标、热键和游戏窗口均使用替身。"""

import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gui
import wheel_calibration as wc

ga, pa, ui = gui.ga, gui.pa, gui.ui
RECT = (0, 0, 2560, 1600)


class GeometryTests(unittest.TestCase):
    def test_estimate_skips_own_title_match(self):
        windows = [(101, "吉他自动弹奏 · NTE"), (102, "NTE"), (103, "NTE 游戏")]
        pids = {101: os.getpid(), 102: 0, 103: os.getpid() + 1}
        with mock.patch.object(pa, "_visible_windows", return_value=windows), \
                mock.patch.object(pa, "window_pid", side_effect=pids.__getitem__):
            self.assertEqual(pa.find_window("NTE"), 101)
            self.assertEqual(wc.CalibrationPanel._game_window(mock.Mock(keyword="nte")), 103)

    def test_cli_calibration_binds_one_window_and_saves_both_coordinate_sets(self):
        points = ga.estimate_wheel(RECT)
        with mock.patch.object(ga, "load_for_calibration", return_value={"pages": {}}), \
                mock.patch.object(ga, "save_chords") as save, \
                mock.patch.object(ga, "_beep"), mock.patch.object(ga.time, "sleep"), \
                mock.patch.object(ga, "cursor_pos", side_effect=points) as cursor, \
                mock.patch.object(pa, "foreground_hwnd", return_value=123) as hwnd, \
                mock.patch.object(pa, "_win_title", return_value="NTE 游戏"), \
                mock.patch.object(ga, "client_rect", return_value=RECT), mock.patch("builtins.print"):
            args = ["--calibrate", "1", "--window", "nte"]
            self.assertEqual(ga.main(args), 0)
            entry = save.call_args.args[0]["pages"]["1"]
            self.assertEqual(entry["pos"], points)
            self.assertEqual(entry["relative"], ga.relative_positions(points, RECT))
            save.reset_mock()
            cursor.side_effect = points
            hwnd.side_effect = [123, 124]
            self.assertEqual(ga.main(args), 1)
            save.assert_not_called()
            with self.assertRaisesRegex(ValueError, "不属于"):
                ga.calibrate("1", ga.CHORD_PAGES["2"])
            save.assert_not_called()

    def test_repeated_strum_repositions_after_window_moves(self):
        points = ga.estimate_wheel(RECT)
        data = ga.with_calibration({"pages": {}}, "1", "chord", points, RECT)
        sender = ga.GuitarSender({}, page=1)
        sender.bind_window(data, 1, 81)
        moved = (-200, 50, 2560, 1600)
        events = [(0, "move", "G"), (0.01, "down", "G"), (0.02, "up", "G")]
        with mock.patch.object(ga, "client_rect", side_effect=[RECT, RECT, RECT, moved, moved]), \
                mock.patch.object(ga, "set_cursor") as move, mock.patch.object(sender, "_click") as click, \
                mock.patch.object(ga, "cursor_pos", side_effect=lambda: move.call_args.args), \
                mock.patch.object(pa, "_sleep_until"):
            sender.play_events(events, 1, threading.Event())
        x, y = points[0]
        cx, cy = ga.wheel_center(points)
        self.assertEqual(move.call_args_list, [mock.call(x, y), mock.call(cx, cy),
                                               mock.call(cx - 200, cy + 50)])
        self.assertEqual(click.call_args_list, [mock.call("up"), mock.call("down"), mock.call("up")])

    def test_cursor_drift_with_unchanged_window_blocks_click(self):
        points = ga.estimate_wheel(RECT)
        data = ga.with_calibration({"pages": {}}, "1", "chord", points, RECT)
        x, y = points[0]
        cx, cy = ga.wheel_center(points)
        events = [(0, "move", "G"), (0.01, "down", "G"), (0.02, "up", "G")]
        for positions, clicks, expected_moves, reason in (
                ([(x + 3, y)], [], [mock.call(x, y)], "光标偏移"),
                ([(x, y), (cx - 2, cy + 2), (cx, cy - 3)],
                 [mock.call("up"), mock.call("down")],
                 [mock.call(x, y), mock.call(cx, cy)], "光标偏移"),
                ([OSError("无法获取位置")], [], [mock.call(x, y)], "无法读取实际光标")):
            sender = ga.GuitarSender({}, page=1)
            sender.bind_window(data, 1, 81)
            with self.subTest(positions=positions), mock.patch.object(ga, "client_rect", return_value=RECT), \
                    mock.patch.object(ga, "set_cursor") as move, mock.patch.object(sender, "_click") as click, \
                    mock.patch.object(ga, "cursor_pos", side_effect=positions) as cursor, \
                    mock.patch.object(pa, "_sleep_until"), self.assertRaisesRegex(RuntimeError, reason):
                sender.play_events(events, 1, threading.Event(), guard=mock.Mock())
            self.assertEqual(move.call_args_list, expected_moves)
            self.assertEqual(cursor.call_count, len(positions))
            self.assertEqual(click.call_args_list, clicks)

    def test_absolute_cursor_drift_and_stop_during_read(self):
        sender = ga.GuitarSender({"G": (10, 20)}, page=1)
        stop = threading.Event()
        events = [(0, "move", "G"), (0.01, "down", "G")]
        with mock.patch.object(ga, "set_cursor"), mock.patch.object(sender, "_click") as click, \
                mock.patch.object(ga, "cursor_pos", return_value=(20, 20)) as cursor, \
                mock.patch.object(pa, "_sleep_until"):
            with self.assertRaisesRegex(RuntimeError, "光标偏移"):
                sender.play_events(events, 1, stop)
            cursor.side_effect = lambda: stop.set() or (10, 20)
            sender.play_events(events, 1, stop)
            click.assert_not_called()

    def test_custom_calibration_order_and_repeated_zero_slots(self):
        points = ga.estimate_wheel(RECT)
        with mock.patch.object(ga, "load_for_calibration", return_value={"pages": {}}) as load, \
                mock.patch.object(ga, "save_chords") as save, mock.patch.object(ga, "_beep"), \
                mock.patch.object(ga.time, "sleep"), mock.patch.object(ga, "cursor_pos", side_effect=points), \
                mock.patch("builtins.print"):
            for names in (list(reversed(ga.CHORD_PAGES["1"])), ["G"] * 6):
                self.assertEqual(ga.main(["--calibrate", "1", *names]), 1)
            load.assert_not_called()
            save.assert_not_called()
            self.assertEqual(ga.main(["--mode", "fret", "--calibrate", "5", *(["Zero"] * 6)]), 0)
            entry = save.call_args.args[0]["pages"]["5"]
            self.assertEqual(entry["names"], ["Zero"] * 6)
            self.assertEqual(entry["pos"], points)

    def test_hexagon_clockwise_and_non_vertical_diameter(self):
        points = ga.hexagon_from_two_points((500, 100), (500, 500))
        self.assertEqual(points, [[500, 100], [673, 200], [673, 400], [500, 500], [327, 400], [327, 200]])
        rotated = ga.hexagon_from_two_points((-801, 102), (-790, 501))
        self.assertEqual(rotated[0], [-801, 102])
        self.assertEqual(rotated[3], [-790, 501])
        for a, b in zip(rotated[:3], rotated[3:]):
            self.assertEqual([a[0] + b[0], a[1] + b[1]], [-1591, 603])
        for bottom in ((10, 10), (10, 0)):
            with self.assertRaises(ValueError):
                ga.hexagon_from_two_points((10, 10), bottom)

    def test_estimate_matches_proportions_and_reference(self):
        points = ga.estimate_wheel(RECT)
        self.assertEqual(points[0], [1774, 438])
        self.assertEqual(points[3], [1774, 984])
        self.assertEqual(ga.wheel_center(points), [1774, 711])
        sample = json.loads(Path(ga.HERE, "chords.example.json").read_text(encoding="utf-8"))
        for actual, expected in zip(points, sample["pages"]["1"]["pos"]):
            self.assertLess(max(abs(a - b) for a, b in zip(actual, expected)), 5)
        shifted = ga.estimate_wheel((-2560, -60, 2560, 1600))
        self.assertEqual(shifted, [[x - 2560, y - 60] for x, y in points])
        for invalid in (None, (0, 0, 0, 800), (0, 0, 100, 2000)):
            with self.assertRaises(ValueError):
                ga.estimate_wheel(invalid)

    def test_client_rect_converts_origin_and_handles_unavailable_windows(self):
        def get_rect(hwnd, output):
            output._obj.right = 1920
            output._obj.bottom = 1080
            return True

        def screen(hwnd, output):
            output._obj.x = -2000
            output._obj.y = 130
            return True

        with mock.patch.object(ga, "USER32") as u:
            u.IsIconic.return_value = False
            u.GetClientRect.side_effect = get_rect
            u.ClientToScreen.side_effect = screen
            self.assertEqual(ga.client_rect(37), (-2000, 130, 1920, 1080))
            self.assertIsNone(ga.client_rect(0))
            u.IsIconic.return_value = True
            self.assertIsNone(ga.client_rect(37))
            u.IsIconic.return_value = False
            u.ClientToScreen.side_effect = OSError("not available")
            self.assertIsNone(ga.client_rect(37))
            u.GetClientRect.side_effect = lambda *_: False
            self.assertIsNone(ga.client_rect(37))

    def test_normalized_coords_follow_window_and_fall_back(self):
        points = ga.estimate_wheel(RECT)
        relative = ga.relative_positions(points, RECT)
        self.assertEqual(ga.absolute_positions(relative, RECT), points)
        shifted = (-2000, 200, 1280, 800)
        scaled = ga.absolute_positions(relative, shifted)
        self.assertEqual(scaled[3], [-2000 + round(points[3][0] / 2), 200 + round(points[3][1] / 2)])
        data = ga.with_calibration({"pages": {"1": {"pos": [[1, 2]]}}}, "5", "fret", points, RECT)
        self.assertEqual(data["wheel_page"], "5")
        self.assertEqual(ga.coords_for(data, 1, "chord", None, shifted)["C"], scaled[3])
        self.assertEqual(ga.coords_for(data, 4, "fret", None)["XXIV"], points[5])
        self.assertEqual(ga.wheel_slots(data, 5), points)
        self.assertEqual(ga.wheel_slots(data, 1, shifted), scaled)
        for page, mode in ((1, "chord"), (4, "fret")):
            summary = gui.calibration_summary(data, page, mode)
            self.assertIn("已校准 6/6", summary)
            self.assertIn("随游戏窗口移动", summary)
            self.assertIn("和弦与品格所有页通用", summary)
        with self.assertRaises(ValueError):
            ga.relative_positions([(-1, 0)], RECT)
        sender = ga.GuitarSender({}, page=1)
        log = mock.Mock()
        sender.bind_window(data, 1, 81, log)
        with mock.patch.object(ga, "client_rect", side_effect=[RECT, shifted, None]) as rect:
            self.assertEqual(sender._position("G"), points[0])
            self.assertEqual(sender._position("C"), scaled[3])
            self.assertEqual(sender._position("A"), points[4])
        rect.assert_called_with(81)
        self.assertIn("绝对坐标", log.call_args.args[0])

    def test_virtual_desktop_warning_and_sendinput_count(self):
        with mock.patch.object(ga, "screen_size", return_value=[1920, 1080]), \
                mock.patch.object(ga, "virtual_desktop", return_value=[-1920, -200, 3840, 1280]) as desk:
            data = ga.with_calibration({"pages": {}}, "1", "chord", ga.estimate_wheel(RECT))
            self.assertEqual(data["virtual_desktop"], data["pages"]["1"]["virtual_desktop"])
            self.assertFalse(ga.calibration_warnings(data, 1, ["1"]))
            desk.return_value = [0, 0, 1920, 1080]
            warnings = ga.calibration_warnings(data, 1, ["2"])
            self.assertTrue(any("虚拟桌面" in msg for msg in warnings))
        with mock.patch.object(ga, "USER32") as u, mock.patch.object(ga, "cursor_pos") as cursor:
            u.GetSystemMetrics.side_effect = {76: -1280, 77: 0, 78: 3200, 79: 1080}.__getitem__
            u.SendInput.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "SendInput"):
                ga.set_cursor(-1280, 0)
            cursor.assert_not_called()
            u.SetCursorPos.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "虚拟桌面"):
                ga.set_cursor(-2000, 0)
            u.SendInput.assert_called_once()

    def test_dpi_fallback_on_false_and_hresult(self):
        with mock.patch.object(ctypes, "windll") as dll:
            dll.user32.SetProcessDpiAwarenessContext.return_value = 0
            dll.shcore.SetProcessDpiAwareness.return_value = 0
            self.assertTrue(ga._enable_dpi_awareness())
            dll.shcore.SetProcessDpiAwareness.assert_called_once_with(2)
            dll.user32.SetProcessDPIAware.assert_not_called()
            dll.shcore.SetProcessDpiAwareness.return_value = -1
            dll.user32.SetProcessDPIAware.return_value = 0
            self.assertFalse(ga._enable_dpi_awareness())
            dll.user32.SetProcessDPIAware.assert_called_once()
            dll.user32.SetProcessDpiAwarenessContext.return_value = 1
            self.assertTrue(ga._enable_dpi_awareness())
            self.assertEqual(dll.shcore.SetProcessDpiAwareness.call_count, 2)

    def test_corruption_recovery_and_relative_roundtrip(self):
        for broken in (b"{broken", b'{"pages":null}', b'{"pages":{"1":{"pos":[[1,2]],"relative":[0]}}}',
                       b'{"virtual_desktop":[1,2,3]}', b"\xff\xfe", b'{"extra":NaN}',
                       b'{"extra":1e500}', b'{"extra":"\\ud800"}'):
            with self.subTest(broken=broken), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(ga, "CHORDS_FILE", str(Path(tmp, "chords.json"))):
                path = Path(ga.CHORDS_FILE)
                path.write_bytes(broken)
                with self.assertRaises(ValueError):
                    ga.load_chords()
                warn = mock.Mock()
                empty = ga.load_for_calibration(warn)
                self.assertEqual(empty, {"pages": {}})
                warn.assert_called_once()
                self.assertEqual(list(Path(tmp).iterdir()), [path])
                self.assertEqual(path.read_bytes(), broken)
                data = ga.with_calibration(empty, 2, "chord", ga.estimate_wheel(RECT), RECT)
                ga.save_chords(data)
                self.assertEqual(ga.load_chords(), data)
                backups = list(Path(tmp).glob("*.bak"))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_bytes(), broken)
                ga.save_chords(data)
                self.assertEqual(list(Path(tmp).glob("*.bak")), backups)


class PanelTests(unittest.TestCase):
    def patch(self, obj, name, **kwargs):
        patcher = mock.patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "chords.json")
        self.patch(ga, "CHORDS_FILE", new=str(self.path))
        root = tk.Tk()
        root.withdraw()
        self.app = gui.App(root, recent_path=str(Path(tmp.name, "recent.json")))
        self.addCleanup(self.app.on_close)
        self.app.mode.set("chord")
        self.app.on_mode_change()
        self.panel = self.app.calibration
        self.overlay = self.patch(wc, "Overlay")
        self.pressed = self.patch(wc, "pressed_keys", return_value=set())
        self.cursor = self.patch(ga, "cursor_pos")
        self.move = self.patch(ga, "set_cursor")
        self.mouse = self.patch(ga, "send_mouse", side_effect=AssertionError("验证期间不能扫弦"))
        self.patch(ga, "GuitarSender", side_effect=AssertionError("验证期间不能演奏"))
        self.patch(pa, "Sender", side_effect=AssertionError("验证期间不能发键"))
        self.patch(pa, "find_window", return_value=207)
        self.patch(pa, "window_pid", return_value=os.getpid() + 1)
        self.rect = self.patch(ga, "client_rect", return_value=RECT)
        self.check = self.patch(ui, "check_playback_window", return_value=207)
        self.patch(ui, "window_elevation", return_value=False)
        self.messages = self.patch(wc, "messagebox")
        self.app.countdown.set(0)

    def tick(self, *keys):
        self.assertTrue(self.panel.active)
        self.panel.after_cancel(self.panel.timer)
        self.pressed.return_value = set(keys)
        self.panel._tick()

    def point(self, xy):
        self.tick()
        self.cursor.return_value = xy
        self.tick("record")

    def test_auto_draft_save_and_discard(self):
        self.panel.auto_btn.invoke()
        self.assertFalse(self.path.exists())
        self.assertEqual(ga.wheel_slots(self.panel.draft, "1"), ga.estimate_wheel(RECT))
        self.panel.discard_btn.invoke()
        self.assertIsNone(self.panel.draft)
        self.assertTrue(self.panel.save_btn.instate(["disabled"]))
        self.assertFalse(self.path.exists())
        self.panel.estimate()
        with mock.patch.object(ga, "save_chords", side_effect=PermissionError):
            self.panel.save_btn.invoke()
            self.messages.showerror.assert_called_once()
            self.assertIsNotNone(self.panel.draft)
        self.panel.save_btn.invoke()
        self.assertIsNone(self.panel.draft)
        self.assertIn("relative", ga.load_chords()["pages"]["1"])
        self.assertTrue(self.path.exists())
        self.mouse.assert_not_called()
        self.move.assert_not_called()

    def test_empty_title_cannot_start_guarded_calibration(self):
        self.app.window_title.set("  ")
        for operation in (self.panel.estimate, self.panel.record, self.panel.verify):
            operation()
            self.assertFalse(self.panel.active)
            self.assertIsNone(self.panel.draft)
            self.assertIn("游戏标题", self.messages.showwarning.call_args.args[1])
        self.overlay.assert_not_called()
        self.move.assert_not_called()

    def test_quick_hotkey_edge_undo_and_mutual_exclusion(self):
        self.panel.quick_btn.invoke()
        self.assertTrue(self.app.start_btn.instate(["disabled"]))
        self.assertTrue(self.app.privileges.button.instate(["disabled"]))
        self.app.start()
        self.panel.record("six")
        self.assertFalse(self.app.playing)
        self.overlay.assert_called_once()
        self.point((500, 100))
        self.tick("record")
        self.cursor.assert_called_once()
        self.assertEqual(self.panel.points, [(500, 100)])
        self.tick("undo")
        self.assertEqual(self.panel.points, [])
        self.point((600, 200))
        self.point((600, 100))
        self.assertTrue(self.panel.active)
        self.point((600, 600))
        self.assertFalse(self.panel.active)
        self.overlay.return_value.close.assert_called_once()
        self.assertFalse(self.app.start_btn.instate(["disabled"]))
        self.assertEqual(ga.wheel_slots(self.panel.draft, 1), ga.hexagon_from_two_points((600, 200), (600, 600)))
        self.assertFalse(self.path.exists())
        self.app.playing = True
        self.panel.record()
        self.panel.verify()
        self.assertFalse(self.panel.active)
        self.app.playing = False

    def test_six_capture_single_replacement_and_cancel(self):
        points = ga.estimate_wheel(RECT)
        self.panel.six_btn.invoke()
        for point in points:
            self.point(tuple(point))
        before = self.panel.draft
        self.assertEqual(ga.wheel_slots(before, 1), points)
        self.panel.sector.current(4)
        self.panel.single_btn.invoke()
        self.tick("cancel")
        self.assertIs(self.panel.draft, before)
        self.assertFalse(self.path.exists())
        self.pressed.return_value = set()
        self.panel.single_btn.invoke()
        self.point((1610, 821))
        self.assertEqual(ga.wheel_slots(before, 1), points)
        points[4] = [1610, 821]
        self.assertEqual(ga.wheel_slots(self.panel.draft, 3), points)
        self.panel.save()
        self.assertEqual(ga.wheel_slots(ga.load_chords(), 4), points)

    def test_manual_absolute_fallback_and_stop(self):
        self.rect.return_value = None
        self.panel.estimate()
        self.messages.showwarning.assert_called_once()
        self.panel.record()
        self.point((640, 160))
        self.app.stop_btn.invoke()
        self.assertFalse(self.panel.active)
        self.assertIsNone(self.panel.timer)
        self.assertFalse(self.path.exists())
        self.panel.record()
        self.point((640, 160))
        self.point((640, 500))
        self.assertNotIn("relative", self.panel.draft["pages"]["1"])
        self.assertIn("绝对坐标", self.panel.hint.get())

    def test_verification_only_moves_six_times_and_is_cancellable(self):
        self.panel.estimate()
        self.app.mode.set("fret")
        self.app.on_mode_change()
        self.app.page.set(5)
        with mock.patch.object(wc.time, "perf_counter", return_value=0) as clock:
            self.panel.verify_btn.invoke()
            self.tick()
            self.move.assert_not_called()
            for i in range(6):
                clock.return_value = 1 + i * 0.41
                self.tick()
                self.tick()
                self.assertEqual(self.move.call_count, i + 1)
            clock.return_value += 0.41
            self.tick()
            self.assertFalse(self.panel.active)
            self.assertEqual(self.move.call_args_list, [mock.call(*p) for p in ga.estimate_wheel(RECT)])
            self.panel.verify()
            clock.return_value += 1
            self.tick()
            self.tick("cancel")
            self.assertFalse(self.panel.active)
            self.assertEqual(self.move.call_count, 7)
        self.assertFalse(self.path.exists())
        self.mouse.assert_not_called()

    def test_verification_stops_on_same_title_switch(self):
        self.panel.estimate()
        self.check.side_effect = [111, 222]
        with mock.patch.object(wc.time, "perf_counter", return_value=0) as clock:
            self.panel.verify()
            clock.return_value = 1
            self.tick()
            clock.return_value = 2
            self.tick()
        self.assertFalse(self.panel.active)
        self.assertIn("切换", self.app.status.get())
        self.move.assert_called_once()

    def test_keyboard_and_wheel_bind_exact_foreground(self):
        for mode in ("keys", "chord", "fret"):
            self.app.window_title.set("   ")
            with self.assertRaisesRegex(ValueError, "游戏标题"):
                self.app._config("", mode, None)
            self.app.window_title.set("测试游戏")
            cfg = self.app._config("", mode, None)
            self.check.side_effect = [321, 321, 322]
            guard = self.app._guard(cfg)
            self.assertEqual(cfg["target"], 321)
            guard()
            with self.assertRaisesRegex(RuntimeError, "已切换"):
                guard()
        self.app.ignore_focus.set(True)
        self.app.window_title.set("")
        self.assertTrue(self.app._config("", "keys", None)["ignore_focus"])


class OverlayTests(unittest.TestCase):
    def test_native_overlay_style_and_cleanup(self):
        root = tk.Tk()
        root.geometry("200x100+40+40")
        root.update()
        self.addCleanup(root.destroy)
        before = pa.foreground_hwnd()
        overlay = wc.Overlay(root, (0, 0, 1920, 1080))
        try:
            overlay.show("校准验证", "F8 记录")
            root.update()
            style = ga.USER32.GetWindowLongW(overlay.hwnd, -20)
            self.assertTrue(style & 0x08000000)  # WS_EX_NOACTIVATE
            self.assertTrue(style & 0x00000008)  # WS_EX_TOPMOST
            self.assertTrue(bool(ga.USER32.IsWindowVisible(overlay.hwnd)))
            self.assertNotEqual(pa.foreground_hwnd(), overlay.hwnd)
            if before:
                self.assertEqual(pa.foreground_hwnd(), before)
        finally:
            overlay.close()
        self.assertFalse(root.winfo_children())

    def test_poll_only_four_hotkeys_and_ignore_low_bit(self):
        for key, action in ((0x77, "record"), (0x08, "undo"), (0x1B, "cancel"), (0x7B, "cancel")):
            with mock.patch.object(ga.USER32, "GetAsyncKeyState",
                                   side_effect=lambda vk: -32768 if vk == key else 1) as state:
                self.assertEqual(wc.pressed_keys(), {action})
                self.assertLessEqual({c.args[0] for c in state.call_args_list}, {0x77, 0x08, 0x1B, 0x7B})


if __name__ == "__main__":
    unittest.main(verbosity=2)
