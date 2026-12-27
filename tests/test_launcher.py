"""从仓库根目录运行 python tests/test_launcher.py，无需游戏或真实键鼠输入。"""

import contextlib
import ctypes
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import launcher  # noqa: E402


class BatchTests(unittest.TestCase):
    def test_utf8_and_full_forwarding(self):
        scripts = sorted(ROOT.glob("*/*.bat"))
        self.assertEqual(len(scripts), 9)
        for script in scripts:
            with self.subTest(script=script.name):
                text = script.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("@echo off\nchcp 65001 >nul\n"))
                self.assertIn("%*", text)
                self.assertNotRegex(text, r"%~?[1-9]")

    @staticmethod
    def run_bat(script, args, cwd):
        command = f'cmd.exe /d /s /c ""{script}" {subprocess.list2cmdline(args)}"'
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                   PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
        return subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, timeout=20,
                              capture_output=True, encoding="utf-8", errors="replace")

    def test_arguments_and_exit_codes_in_cmd(self):
        # 复制入口并替换 Python 端，哪怕将来又截断了 --dry-run 也不会实际操作键鼠。
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "中文 (空 格) !")
            folder.mkdir()
            for name in ("piano_auto", "guitar_auto", "guitar_keys", "_live_check"):
                (folder / (name + ".py")).write_text(
                    "import json,sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(37)\n", encoding="utf-8")
            for path in ROOT.glob("*/*.bat"):
                if path.name.startswith("启动"):
                    continue
                with self.subTest(script=path.name):
                    script = Path(shutil.copyfile(path, folder / path.name))
                    args = [str(folder / "自选 曲谱 (1)!.txt"), "--countdown", "0", "--speed", "1.1",
                            "--limit", "2", "--loop", "--window", "游戏 窗口", "--dry-run"]
                    result = self.run_bat(script, args, tmp)
                    self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
                    argv = json.loads(next(line for line in result.stdout.splitlines() if line.startswith("[")))
                    self.assertEqual(argv[-len(args):], args)

    def test_sample_defaults_and_dry_run_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for script in ("piano/拖入曲谱弹奏.bat", "guitar/弹奏示范.bat", "guitar/弹奏(品格).bat",
                           "guitar/弹奏(键位).bat", "guitar/检查跨页.bat"):
                with self.subTest(script=script):
                    result = self.run_bat(ROOT / script, ["--dry-run"], tmp)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("时间轴", result.stdout)
            for script, flag in (("测试鼠标.bat", "--click-test"), ("校准和弦.bat", "--calibrate")):
                with self.subTest(script=script):
                    result = self.run_bat(ROOT / "guitar" / script, ["--dry-run"], tmp)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("不能与 " + flag, result.stderr)


class PlaybackSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        piano, guitar = launcher.load_guis()
        cls.pa, cls.ga, cls.gk, cls.ui = piano.pa, guitar.ga, guitar.gk, piano.ui

    def live_cases(self):
        piano = str(ROOT / "piano/scores/twinkle.txt")
        wheel = str(ROOT / "guitar/songs/example.txt")
        return ((self.pa, [piano]), (self.pa, ["--self-test"]),
                (self.gk, [piano]), (self.gk, ["--key-test", "L"]),
                (self.ga, [wheel]), (self.ga, ["--click-test", "G"]))

    def test_window_required_before_loading_devices_or_calibration(self):
        with mock.patch.object(self.pa, "start_panic", side_effect=AssertionError), \
                mock.patch.object(self.ga, "load_chords", side_effect=AssertionError), \
                mock.patch.object(self.pa, "read_score", side_effect=AssertionError):
            for module, argv in (*self.live_cases(), (self.gk, ["--self-test"]), (self.ga, ["--self-test"])):
                for suffix in ([], ["--window", "  "]):
                    with self.subTest(module=module.__name__, argv=argv, suffix=suffix), \
                            contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as exc:
                        module.main(argv + suffix)
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn("--window", err.getvalue())
                    if not suffix:
                        self.assertIn("--ignore-focus", err.getvalue())

    def test_piano_self_test_countdown(self):
        with mock.patch.object(self.pa, "start_panic"), \
                mock.patch.object(self.pa.cli_common, "countdown", return_value=False) as countdown, \
                mock.patch.object(self.pa, "_make_sender", side_effect=AssertionError), \
                contextlib.redirect_stdout(io.StringIO()):
            for options, seconds in (([], 3), (["--countdown", "2.5"], 2.5), (["--countdown", "0"], 0)):
                self.assertEqual(self.pa.main(["--self-test", "--window", "游戏", *options]), 0)
                self.assertEqual(countdown.call_args.args[0], seconds)

    def test_keyboard_hold_minimum_in_cli_and_engine(self):
        for module in (self.pa, self.gk):
            with self.subTest(module=module.__name__), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as exc:
                module.main(["--mapping", "--hold", "0.049"])
            self.assertEqual(exc.exception.code, 2)
            self.assertIn("0.05", err.getvalue())
        for sustain in (True, False):
            for build in (lambda h: self.pa.build_actions([(0, 0.001, 60)], 48, h, sustain),
                          lambda h: self.gk.build_actions([(0, 0.001, 60)], h, sustain)):
                with self.assertRaisesRegex(ValueError, "0.05"):
                    build(0.049)
                self.assertEqual(build(0.05)[-1][0], 0.05)

    def test_output_callbacks_leave_process_stdout_untouched(self):
        notes = [(0, 0.1, 60)]
        events = [(0, "move", "G"), (0.05, "down", "G")]
        with mock.patch.object(self.ga, "load_chords", return_value={"pages": {}}), \
                mock.patch.object(self.pa, "is_elevated", return_value=False):
            for function, args in ((self.pa.show, (notes, 48)), (self.pa.print_mapping, (48,)),
                                   (self.pa.probe, (0,)), (self.gk.show, (notes,)), (self.gk.print_mapping, ()),
                                   (self.ga.show_events, (events,)), (self.ga.print_mapping, ())):
                lines = []
                with self.subTest(function=function), contextlib.redirect_stdout(io.StringIO()) as out:
                    function(*args, write=lines.append)
                    self.assertEqual(out.getvalue(), "")
                    function(*args)
                    self.assertTrue(lines)
                    self.assertEqual(out.getvalue(), "\n".join(lines) + "\n")
        stop = threading.Event()
        stop.set()
        with mock.patch.object(self.pa, "foreground_hwnd", side_effect=AssertionError):
            self.pa.probe(8, write=mock.Mock(side_effect=AssertionError), stop_evt=stop)

    def test_cli_privilege_and_window_mismatch_block_all_senders(self):
        data = {"pages": {"1": {"pos": [[i, i] for i in range(6)]}}}
        with mock.patch.object(self.pa, "start_panic"), \
                mock.patch.object(self.ga, "load_chords", return_value=data), \
                mock.patch.object(self.pa, "_make_sender", side_effect=AssertionError), \
                mock.patch.object(self.ga, "GuitarSender", side_effect=AssertionError), \
                mock.patch.object(self.pa, "foreground_hwnd", return_value=123), \
                mock.patch.object(self.pa, "window_pid", return_value=os.getpid() + 1), \
                mock.patch.object(self.pa, "_win_title", return_value="NTE 游戏"), \
                mock.patch.object(self.ui, "current_elevation", return_value=False), \
                mock.patch.object(self.ui, "window_elevation", return_value=True), \
                mock.patch.object(self.ui, "relaunch_as_admin", side_effect=AssertionError):
            for module, argv in self.live_cases():
                for options, message in ((["--window", "无关标题"], "不匹配"),
                                         (["--window", "nte"], "UIPI"), (["--ignore-focus"], "UIPI")):
                    with self.subTest(module=module.__name__, argv=argv, options=options), \
                            contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(module.main([*argv, "--countdown", "0", *options]), 1)
                    self.assertIn(message, out.getvalue())
                    if message == "UIPI":
                        self.assertIn("UAC", out.getvalue())

    def test_same_title_window_switch_during_live_cli(self):
        data = {"pages": {"1": {"pos": [[i, i] for i in range(6)]}}}
        for module, argv in self.live_cases():
            with self.subTest(module=module.__name__, argv=argv), \
                    contextlib.redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(self.pa, "start_panic"), mock.patch.object(self.pa, "_sleep_until"), \
                    mock.patch.object(self.pa, "foreground_hwnd", return_value=101) as hwnd, \
                    mock.patch.object(self.pa, "window_pid", return_value=os.getpid() + 1), \
                    mock.patch.object(self.pa, "_win_title", return_value="NTE 游戏"), \
                    mock.patch.object(self.ui, "window_elevation", return_value=False), \
                    mock.patch.object(self.ga, "load_chords", return_value=data), \
                    mock.patch.object(self.ga, "set_cursor") as move, \
                    mock.patch.object(self.ga, "send_mouse", side_effect=AssertionError), \
                    mock.patch.object(self.pa, "_make_sender") as make:
                def switch(*_):
                    hwnd.return_value = 202

                make.return_value.key_down.side_effect = switch
                move.side_effect = switch
                self.assertEqual(module.main([*argv, "--countdown", "0", "--window", "nte"]), 1)
                self.assertIn("前台窗口已切换", out.getvalue())
                if module is self.ga:
                    move.assert_called_once()
                    make.assert_not_called()
                else:
                    self.assertEqual(make.call_args.kwargs["hwnd"], 101)
                    make.return_value.key_down.assert_called_once()
                    make.return_value.release_all.assert_called_once()

    def test_cli_ignore_focus_warns_before_countdown_and_checks_privilege(self):
        data = {"pages": {"1": {"pos": [[i, i] for i in range(6)]}}}
        with mock.patch.object(self.pa, "start_panic"), \
                mock.patch.object(self.ga, "load_chords", return_value=data), \
                mock.patch.object(self.pa, "_make_sender"), mock.patch.object(self.pa, "play"), \
                mock.patch.object(self.ga, "GuitarSender"), \
                mock.patch.object(self.ui, "check_playback_window", return_value=123) as check, \
                mock.patch.object(self.ui, "window_elevation", return_value=None), \
                mock.patch.object(self.ui, "foreground_guard", side_effect=AssertionError):
            for module, argv in self.live_cases():
                with self.subTest(module=module.__name__, argv=argv), \
                        contextlib.redirect_stdout(io.StringIO()) as out, \
                        mock.patch.object(self.pa.cli_common, "countdown") as countdown:
                    def ready(seconds, *_):
                        self.assertEqual(seconds, 1.5)
                        self.assertIn("--ignore-focus", out.getvalue())
                        self.assertIn("风险", out.getvalue())
                        return True
                    countdown.side_effect = ready
                    self.assertEqual(module.main([*argv, "--countdown", "1.5", "--ignore-focus"]), 0)
                    countdown.assert_called_once()
                    check.assert_called_with(None)
                    self.assertIn("权限无法确认", out.getvalue())

    def test_stop_during_final_wait_drops_event(self):
        for progress in (None, mock.Mock()):
            for mode in ("piano", "keys", "wheel"):
                stop, sender = threading.Event(), mock.Mock()
                with self.subTest(mode=mode, progress=progress is not None), \
                        mock.patch.object(self.pa, "_sleep_until", side_effect=lambda _, evt: evt.set()), \
                        mock.patch.object(self.ga, "set_cursor") as move, \
                        mock.patch.object(self.ga, "send_mouse") as mouse:
                    if mode == "wheel":
                        wheel = self.ga.GuitarSender({"G": (10, 20)})
                        wheel.play_events([(0.05, "move", "G"), (0.06, "down", "G")],
                                          1, stop, on_progress=progress)
                    else:
                        notes = [(0.05, 0.5, 60)]
                        actions = (self.pa.build_actions(notes, 48, 0.1, False) if mode == "piano"
                                   else self.gk.build_actions(notes))
                        self.pa.play(actions, 1, 0, stop, sender, on_progress=progress)
                    self.assertTrue(stop.is_set())
                    self.assertFalse(sender.mock_calls)
                    move.assert_not_called()
                    mouse.assert_not_called()

    def test_stop_during_compound_action(self):
        stop = threading.Event()
        sender = mock.Mock()
        sender.mod_on.side_effect = lambda _: stop.set()
        self.pa.play([(0, 1, "down", "A", "shift")], 1, 0, stop, sender)
        sender.key_down.assert_not_called()
        stop.clear()
        wheel = self.ga.GuitarSender({}, page="1")
        with mock.patch.object(wheel, "_tap", side_effect=lambda _: stop.set()) as tap:
            wheel.play_events([(0, "switch", "4")], 1, stop)
        tap.assert_called_once_with("T")
        self.assertEqual(wheel.page, 2)

    def test_stop_releases_held_input_without_starting_another_action(self):
        listeners = []
        with mock.patch.object(self.pa, "start_panic", side_effect=listeners.append), \
                mock.patch.object(self.ui, "check_playback_window", return_value=123), \
                mock.patch.object(self.ui, "window_elevation", return_value=False), \
                mock.patch.object(self.gk, "Sender") as factory, contextlib.redirect_stdout(io.StringIO()):
            sender = factory.return_value
            sender.key_down.side_effect = lambda _: listeners[0].set()
            self.assertEqual(self.gk.main(["--key-test", "l", "--countdown", "0", "--window", "游戏"]), 0)
            sender.key_down.assert_called_once_with("L")
            sender.release_all.assert_called_once()

        stop = threading.Event()
        wheel = self.ga.GuitarSender({"G": (10, 20)}, click_hold=0.001)
        with mock.patch.object(self.ga, "cursor_pos", return_value=(10, 20)), \
                mock.patch.object(self.ga, "send_mouse", side_effect=lambda _: stop.set()) as mouse:
            wheel.play_events([(0, "down", "G"), (0, "up", "G")], 1, stop)
        self.assertEqual(mouse.call_args_list, [mock.call(self.ga.MOUSEEVENTF_RIGHTDOWN),
                                                mock.call(self.ga.MOUSEEVENTF_RIGHTUP)])

    def test_dry_run_rejects_tests_and_calibration_before_input(self):
        for module, flags in (
            (self.pa, ["--self-test"]), (self.gk, ["--key-test", "L"]),
            (self.ga, ["--click-test", "G"]), (self.ga, ["--calibrate", "1"]),
            (self.gk, ["--self-test"]), (self.ga, ["--self-test"]),
        ):
            for argv in (["--dry-run"] + flags, flags + ["--dry-run"]):
                error = io.StringIO()
                with self.subTest(module=module.__name__, argv=argv), \
                        contextlib.redirect_stderr(error), \
                        mock.patch.object(self.pa, "run_self_test", side_effect=AssertionError), \
                        mock.patch.object(self.pa, "start_panic", side_effect=AssertionError), \
                        mock.patch.object(self.gk, "Sender", side_effect=AssertionError), \
                        mock.patch.object(self.ga, "load_chords", side_effect=AssertionError), \
                        mock.patch.object(self.ga, "calibrate", side_effect=AssertionError):
                    with self.assertRaises(SystemExit) as exc:
                        module.main(argv)
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn("--dry-run", error.getvalue())
                    self.assertIn("不能与 " + flags[0], error.getvalue())

    def test_cli_stop_before_countdown_prevents_input(self):
        data = {"pages": {"1": {"pos": [[i, i] for i in range(6)]}}}
        with mock.patch.object(self.pa, "start_panic", side_effect=lambda stop: stop.set()), \
                mock.patch.object(self.pa, "_make_sender", side_effect=AssertionError), \
                mock.patch.object(self.ga, "GuitarSender", side_effect=AssertionError), \
                mock.patch.object(self.ga, "load_chords", return_value=data), \
                mock.patch.object(self.ga, "_beep", side_effect=AssertionError), \
                contextlib.redirect_stdout(io.StringIO()):
            for module, argv in self.live_cases():
                with self.subTest(module=module.__name__, argv=argv):
                    self.assertEqual(module.main([*argv, "--window", "游戏"]), 0)


class PrivilegeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.piano, cls.guitar = launcher.load_guis()
        cls.ui, cls.pa = cls.piano.ui, cls.piano.pa

    def test_token_elevation_and_handle_cleanup(self):
        kernel, adv = mock.Mock(), mock.Mock()
        handle, token = 0x100000044, 0x100000066
        kernel.OpenProcess.return_value = handle

        def open_token(process, access, ptr):
            self.assertEqual((process, access), (handle, 8))
            ptr._obj.value = token
            return True

        adv.OpenProcessToken.side_effect = open_token
        for result in (True, False, None):
            def query(h, info, ptr, length, returned):
                self.assertEqual((h.value, info, length), (token, 20, 4))
                if result is None:
                    return False
                ptr._obj.value = int(result)
                returned._obj.value = 4
                return True

            adv.GetTokenInformation.side_effect = query
            with self.subTest(result=result), mock.patch.object(ctypes, "WinDLL", side_effect=[kernel, adv]):
                self.assertIs(self.pa.is_elevated(1234), result)
            kernel.OpenProcess.assert_called_with(0x1000, False, 1234)
            self.assertIs(kernel.OpenProcess.restype, ctypes.wintypes.HANDLE)
            self.assertEqual(kernel.CloseHandle.call_count, 2)
            self.assertEqual(kernel.CloseHandle.call_args_list[0].args[0].value, token)
            kernel.CloseHandle.assert_called_with(handle)
            kernel.reset_mock()

    def test_denied_process_token_and_unknown_target(self):
        kernel, adv = mock.Mock(), mock.Mock()
        with mock.patch.object(ctypes, "WinDLL", side_effect=[kernel, adv] * 2):
            kernel.OpenProcess.return_value = 0
            self.assertIsNone(self.pa.is_elevated(9))
            kernel.CloseHandle.assert_not_called()
            kernel.OpenProcess.return_value = 17
            adv.OpenProcessToken.return_value = False
            self.assertIsNone(self.pa.is_elevated(9))
            kernel.CloseHandle.assert_called_once_with(17)
        with mock.patch.object(self.pa, "window_pid", side_effect=OSError):
            self.assertIsNone(self.ui.window_elevation(5))
        with mock.patch.object(self.pa, "is_elevated", return_value=True) as elevated, \
                mock.patch.object(self.pa, "window_pid", return_value=987) as pid:
            self.assertIs(self.ui.current_elevation(), True)
            elevated.assert_called_with(os.getpid())
            self.assertIs(self.ui.window_elevation(543), True)
            pid.assert_called_with(543)
            elevated.assert_called_with(987)

    def test_relaunch_arguments_source_frozen_and_unicode(self):
        folder = r"C:\便携 测试\含 空格"
        for frozen in (True, False):
            for mode in ("piano", "guitar"):
                shell = mock.Mock()
                exe = os.path.join(folder, "NTE-Auto-Music.exe" if frozen else r"Python 安装\python.exe")
                with self.subTest(frozen=frozen, mode=mode), \
                        mock.patch.object(sys, "frozen", frozen, create=True), \
                        mock.patch.object(sys, "executable", exe), \
                        mock.patch.object(sys, "argv", ["tool", "--loop", "private file.mid"]), \
                        mock.patch.object(self.pa, "app_root", return_value=folder), \
                        mock.patch.object(ctypes, "WinDLL", return_value=shell):
                    self.assertTrue(self.ui.relaunch_as_admin(mode, 321))
                shell.ShellExecuteExW.assert_called_once()
                info = shell.ShellExecuteExW.call_args.args[0]._obj
                self.assertEqual(info.cbSize, ctypes.sizeof(self.ui._ShellExecuteInfo))
                self.assertEqual((info.hwnd, info.lpVerb, info.lpFile), (321, "runas", exe))
                self.assertEqual(info.lpDirectory, folder)
                prefix = "" if frozen else f'"{folder}\\launcher.py" '
                self.assertEqual(info.lpParameters, prefix + "--" + mode)
        with self.assertRaises(ValueError):
            self.ui.relaunch_as_admin("piano --loop")

    def test_shell_cancel_and_failure(self):
        shell = mock.Mock()
        shell.ShellExecuteExW.return_value = False
        with mock.patch.object(ctypes, "WinDLL", return_value=shell), \
                mock.patch.object(ctypes, "get_last_error", side_effect=[1223, 5]):
            self.assertFalse(self.ui.relaunch_as_admin("guitar"))
            with self.assertRaises(OSError) as error:
                self.ui.relaunch_as_admin("piano")
            self.assertEqual(error.exception.winerror, 5)

    def test_privilege_decision_matrix(self):
        for own in (False, True, None):
            for target in (False, True, None):
                log = mock.Mock()
                with self.subTest(own=own, target=target), \
                        mock.patch.object(self.ui, "window_elevation", return_value=target), \
                        mock.patch.object(self.ui, "relaunch_as_admin", side_effect=AssertionError):
                    if own is False and target is True:
                        with self.assertRaisesRegex(self.ui.ElevationRequired, "UIPI"):
                            self.ui.check_privilege(111, own, log)
                    else:
                        self.ui.check_privilege(111, own, log)
                    if None in (own, target):
                        self.assertIn("无法确认", log.call_args.args[0])
                    else:
                        log.assert_not_called()

    def test_explicit_restart_button_cancel_decline_and_success(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        log, close = mock.Mock(), mock.Mock()
        for state in (False, True, None):
            with mock.patch.object(self.ui, "current_elevation", return_value=state):
                bar = self.ui.PrivilegeBar(root, "piano", log, close)
            self.assertEqual(bar.button.instate(["disabled"]), state is True)
            self.assertEqual(bar.button["text"], "已是管理员" if state else "以管理员身份重启（UAC）")
            bar.set_busy(True)
            self.assertTrue(bar.button.instate(["disabled"]))
            bar.set_busy(False)
        with mock.patch.object(self.ui, "relaunch_as_admin", side_effect=[False, OSError("拒绝"), True]) as launch, \
                mock.patch.object(self.ui, "messagebox") as msg:
            msg.askyesno.return_value = False
            bar.prompt()
            self.assertIn("UIPI", msg.askyesno.call_args.args[1])
            self.assertEqual(msg.askyesno.call_args.kwargs["default"], "no")
            launch.assert_not_called()
            bar.button.invoke()
            self.assertIn("取消", log.call_args.args[0])
            bar.button.invoke()
            msg.showerror.assert_called_once()
            close.assert_not_called()
            self.assertTrue(root.winfo_exists())
            msg.askyesno.return_value = True
            bar.prompt()
            close.assert_called_once_with()
            self.assertEqual(launch.call_count, 3)

    def test_both_guis_stop_before_sender_and_prompt_on_main_thread(self):
        for gui in (self.piano, self.guitar):
            root = tk.Tk()
            root.withdraw()
            with self.subTest(gui=gui.__name__), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(self.ui, "current_elevation", return_value=False), \
                    mock.patch.object(self.ui, "window_elevation", return_value=True), \
                    mock.patch.object(self.ui, "check_playback_window", return_value=345), \
                    mock.patch.object(self.pa, "start_panic"), \
                    mock.patch.object(self.pa, "_make_sender", side_effect=AssertionError), \
                    mock.patch.object(self.guitar.gk, "Sender", side_effect=AssertionError), \
                    mock.patch.object(self.ui, "relaunch_as_admin", side_effect=AssertionError), \
                    mock.patch.object(self.ui.messagebox, "askyesno", return_value=False) as ask:
                app = gui.App(root, recent_path=str(Path(folder, "recent.json")))
                app.window_title.set("测试")
                app.countdown.set(0)
                calls = []

                def decline(*args, **kwargs):
                    calls.append(threading.current_thread())
                    root.after(0, root.quit)
                    return False

                ask.side_effect = decline
                root.after(0, app.start)
                timeout = root.after(3000, root.quit)
                root.mainloop()
                root.after_cancel(timeout)
                try:
                    self.assertEqual(calls, [threading.main_thread()])
                    self.assertFalse(app.playing)
                    self.assertIn("UIPI", app.logbox.get("1.0", "end"))
                    self.assertTrue(root.winfo_exists())
                finally:
                    app.on_close()


class LauncherTests(unittest.TestCase):
    def test_scaling_and_work_area_limit(self):
        piano, guitar = launcher.load_guis()
        ui = piano.ui
        with mock.patch.object(ctypes, "WinDLL") as dll:
            def fill(handle, info):
                self.assertEqual(handle, 123)
                value = ctypes.cast(info, ctypes.POINTER(ui._MonitorInfo)).contents
                self.assertEqual(value.cbSize, ctypes.sizeof(value))
                value.rcWork = ui.wt.RECT(-800, 10, 0, 580)
                return True

            dll.return_value.MonitorFromWindow.return_value = 123
            dll.return_value.GetMonitorInfoW.side_effect = fill
            self.assertEqual(ui.work_area(mock.Mock()), (-800, 10, 800, 570))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ui, "work_area", return_value=(-800, 10, 800, 570)), \
                mock.patch.object(ctypes.windll.user32, "GetDpiForWindow", return_value=144):
            for gui in (piano, guitar):
                with self.subTest(gui=gui.__name__):
                    root = tk.Tk()
                    root.withdraw()
                    app = gui.App(root, recent_path=str(Path(tmp, "recent.json")))
                    try:
                        self.assertAlmostEqual(float(root.tk.call("tk", "scaling")), 2, delta=0.05)
                        self.assertEqual(root.maxsize(), (776, 498))
                        self.assertTrue(all(a <= b for a, b in zip(root.minsize(), root.maxsize())))
                        widgets = root.winfo_children()
                        for w in widgets:
                            widgets.extend(w.winfo_children())
                        holds = [w for w in widgets if isinstance(w, ui.ttk.Spinbox)
                                 and str(w["textvariable"]) == str(app.hold)]
                        self.assertEqual([float(w["from"]) for w in holds], [0.05])
                    finally:
                        app.on_close()

    def test_arguments(self):
        self.assertFalse(any(vars(launcher.parse_args([])).values()))
        for option in ("piano", "guitar", "self-check"):
            args = launcher.parse_args(["--" + option])
            self.assertTrue(getattr(args, option.replace("-", "_")))
        for argv in (["--piano", "--guitar"], ["--piano", "--self-check"],
                     ["--guitar", "--self-check"], ["--pian"], ["--unknown"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    launcher.parse_args(argv)
                self.assertEqual(error.exception.code, 2)

    def test_direct_and_cancel(self):
        piano, guitar = mock.Mock(), mock.Mock()
        piano.main.return_value = 0
        guitar.main.return_value = None
        with mock.patch.object(launcher, "load_guis", return_value=(piano, guitar)), \
                mock.patch.object(launcher, "choose_instrument", return_value=None) as choose:
            self.assertEqual(launcher.main(["--piano"]), 0)
            self.assertEqual(launcher.main(["--guitar"]), 0)
            choose.assert_not_called()
            self.assertEqual(launcher.main([]), 0)
            choose.assert_called_once_with()
            piano.main.assert_called_once_with()
            guitar.main.assert_called_once_with()

    def test_chooser_buttons_and_warning(self):
        # 在隐藏窗口里调用 Tk 按钮命令，不移动鼠标、不启动演奏。
        for caption, result in (("钢琴", "piano"), ("吉他", "guitar"), ("新手一键试听", "preview")):
            root = tk.Tk()
            root.withdraw()

            def select():
                self.assertEqual(root.title(), "《异环》钢琴与吉他自动弹奏工具箱")
                controls = root.winfo_children()
                for widget in controls:
                    controls.extend(widget.winfo_children())
                texts = "".join(w["text"] for w in controls if isinstance(w, tk.Label))
                self.assertIn("ACE", texts)
                self.assertIn("先试听再实弹", texts)
                buttons = {w["text"]: w for w in controls if isinstance(w, tk.Button)}
                self.assertIn("前 10 秒", texts)
                self.assertEqual(set(buttons), {"钢琴", "吉他", "新手一键试听"})
                buttons[caption].invoke()

            with mock.patch.object(tk, "Tk", return_value=root), \
                    mock.patch.object(root, "deiconify"), \
                    mock.patch.object(root, "mainloop", side_effect=select):
                self.assertEqual(launcher.choose_instrument(), result)

    def test_instrument_startup_and_preview(self):
        piano, guitar = launcher.load_guis()
        for instrument, gui, title in (("piano", piano, "钢琴"), ("guitar", guitar, "吉他"),
                                       ("preview", piano, "钢琴")):
            with self.subTest(instrument=instrument), tempfile.TemporaryDirectory() as tmp:
                root = tk.Tk()
                root.withdraw()
                real_app = gui.App
                created = []

                def build(window):
                    created.append(real_app(window))
                    return created[-1]

                try:
                    store = Path(tmp, "nte-auto-music", "guitar_recent.json" if gui is guitar else "piano_recent.json")
                    gui.pa.record_recent_score(str(store), str(ROOT / "piano/scores/birthday.txt"))
                    with mock.patch.dict(os.environ, LOCALAPPDATA=tmp), \
                            mock.patch.object(tk, "Tk", return_value=root), \
                            mock.patch.object(root, "mainloop"), \
                            mock.patch.object(gui, "App", side_effect=build), \
                            mock.patch.object(launcher, "choose_instrument", return_value=instrument), \
                            mock.patch.object(gui, "messagebox") as messages, \
                            mock.patch.object(gui.pa, "start_panic", side_effect=AssertionError), \
                            mock.patch.object(guitar.ga, "send_mouse", side_effect=AssertionError):
                        self.assertEqual(launcher.main([]), 0)
                        app = created[0]
                        self.assertEqual(Path(app.path.get()).name, "twinkle.txt")
                        self.assertEqual(Path(app.combo["values"][0]).name, "birthday.txt")
                        app.window_title.set("")
                        if instrument != "preview":
                            app.preview_btn.invoke()
                        root.update()
                    self.assertIn(title, root.title())
                    self.assertEqual(len(created), 1)
                    self.assertEqual(Path(app.recent_path).parent, Path(tmp, "nte-auto-music"))
                    self.assertFalse(messages.mock_calls)
                    app._drain_log()
                    output = app.logbox.get("1.0", "end")
                    self.assertIn("动作数：84" if gui is guitar else "音符 42 个", output)
                    if instrument == "preview":
                        self.assertIn("前 10 秒", app.status.get())
                        times = [float(line.split("s")[0]) for line in output.splitlines() if "→" in line]
                        self.assertTrue(9 <= max(times) < 10, times)
                    self.assertFalse(app.playing)
                finally:
                    if created:
                        created[0].on_close()
                    else:
                        root.destroy()

    def test_self_check_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CI="true", PYTHONUTF8="0", PYTHONIOENCODING="cp936", LOCALAPPDATA=tmp)
            result = subprocess.run(
                [sys.executable, str(ROOT / "launcher.py"), "--self-check"],
                cwd=tmp, env=env, capture_output=True, encoding="utf-8", timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(launcher.VERSION, "1.0.2")
            self.assertEqual(result.stdout.strip(), f"[OK] {launcher.TITLE} v1.0.2 离线自检通过")
            self.assertEqual(result.stderr, "")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_missing_quick_preview_sample_does_not_open_recent_score(self):
        piano, _ = launcher.load_guis()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, LOCALAPPDATA=tmp), \
                mock.patch.object(tk, "Tk", return_value=root), \
                mock.patch.object(root, "mainloop", side_effect=root.update), \
                mock.patch.object(piano, "SAMPLE", "scores/missing.txt"), \
                mock.patch.object(piano, "messagebox") as messages, \
                mock.patch.object(piano.pa, "read_score") as read:
            recent = Path(tmp, "nte-auto-music", "piano_recent.json")
            piano.pa.record_recent_score(str(recent), str(ROOT / "piano/scores/birthday.txt"))
            self.assertEqual(piano.main(quick_preview=True), 0)
            messages.showerror.assert_called_once()
            read.assert_not_called()

    def test_encoding_handles_unavailable_and_replaced_streams(self):
        from piano.cli_common import configure_utf8

        out, err = mock.Mock(), mock.Mock()
        out.reconfigure.side_effect = io.UnsupportedOperation
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            configure_utf8()
        for stream in (out, err):
            stream.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(sys, "stdout", None):
            configure_utf8()

    def test_cli_utf8_pipes_with_legacy_code_page(self):
        env = dict(os.environ, CI="true", PYTHONUTF8="0", PYTHONIOENCODING="cp936")
        for script in ("piano/piano_auto.py", "guitar/guitar_auto.py", "guitar/guitar_keys.py"):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, str(ROOT / script), "--help"],
                                        env=env, capture_output=True, encoding="utf-8", timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("自动弹奏", result.stdout)
                self.assertEqual(result.stderr, "")
                # 用无效的中文选项验证错误流，也不会触发实弹。
                result = subprocess.run([sys.executable, str(ROOT / script), "--无效选项"],
                                        env=env, capture_output=True, encoding="utf-8", timeout=20)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--无效选项", result.stderr)

    def test_self_check_no_window_or_input_even_without_console(self):
        piano, guitar = launcher.load_guis()
        with mock.patch.object(tk, "Tk", side_effect=AssertionError), \
                mock.patch.object(piano.pa, "start_panic", side_effect=AssertionError), \
                mock.patch.object(guitar.ga, "send_mouse", side_effect=AssertionError), \
                mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            self.assertEqual(launcher.main(["--self-check"]), 0)
            with mock.patch.object(launcher, "load_guis", side_effect=ImportError):
                self.assertEqual(launcher.main(["--self-check"]), 1)

    def test_broken_resources_fail_self_check(self):
        piano, guitar = launcher.load_guis()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(piano, "SCORES", str(Path(tmp, "missing"))):
                self.assertEqual(launcher.self_check(), 1)
            Path(tmp, "example.txt").write_text("G", encoding="utf-8")
            with mock.patch.object(guitar, "SONGS", tmp):
                self.assertEqual(launcher.self_check(), 1)


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.python = sys.executable
        self.piano, self.guitar = launcher.load_guis()
        self.pa, self.ga = self.piano.pa, self.guitar.ga
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.portable = Path(tmp.name, "便携 版")
        self.internal = self.portable / "_internal"
        self.chords = self.portable / "guitar" / "chords.json"
        self.chords.parent.mkdir(parents=True)
        self.chords.write_text('{"pages": {}}', encoding="utf-8")
        self.local = Path(tmp.name, "local")
        self.legacy = self.local / "nte-auto-music" / "chords.json"
        for patch in (
            mock.patch.dict(os.environ, LOCALAPPDATA=str(self.local)),
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(self.internal), create=True),
            mock.patch.object(sys, "executable", str(self.portable / "NTE-Auto-Music.exe")),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.fallback = Path(self.ga._fallback_file(str(self.chords)))

    def test_source_ignores_bundle_paths(self):
        with mock.patch.object(sys, "frozen", False):
            self.assertEqual(Path(self.pa.app_root()), ROOT)
            self.assertEqual(Path(self.piano.SCORES), ROOT / "piano" / "scores")
            self.assertEqual(Path(self.guitar.SONGS), ROOT / "guitar" / "songs")
            local = ROOT / "guitar/chords.local.json"
            self.assertEqual(Path(self.ga.resolve_chords_file()), local if local.is_file() else ROOT / "guitar/chords.json")

    def test_source_calibration_preserves_tracked_default(self):
        local = self.chords.with_name("chords.local.json")
        data = {"pages": {"1": {"names": ["G"], "pos": [[10, 20]]}}}
        with mock.patch.object(sys, "frozen", False), \
                mock.patch.object(self.pa, "app_root", return_value=str(self.portable)), \
                mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)):
            self.assertEqual(self.ga.load_chords(), {"pages": {}})
            self.ga.save_chords(data)
            self.assertEqual(Path(self.ga.CHORDS_FILE), local)
            self.assertEqual(Path(self.ga.resolve_chords_file()), local)
            self.assertEqual(self.ga.load_chords(), data)
            self.assertEqual(json.loads(self.chords.read_text(encoding="utf-8")), {"pages": {}})
        self.assertEqual(Path(self.ga.resolve_chords_file()), self.chords)

    def test_empty_default_never_uses_example(self):
        default = ROOT / "guitar/chords.json"
        example = ROOT / "guitar/chords.example.json"
        self.assertEqual(json.loads(default.read_text(encoding="utf-8")), {"pages": {}})
        with mock.patch.object(self.ga, "CHORDS_FILE", str(example)):
            sample = self.ga.load_chords()
            self.assertEqual(sample["screen"], [2560, 1600])
            self.assertEqual(len(self.ga.calibrated_pages(sample)), 5)
        shutil.copyfile(example, self.chords.with_name("chords.example.json"))
        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)):
            self.assertEqual(self.ga.load_chords(), {"pages": {}})
            self.chords.unlink()
            self.assertEqual(self.ga.load_chords(), {"pages": {}})
            self.assertFalse(self.chords.exists())

    def test_frozen_external_then_internal_per_directory(self):
        self.assertEqual(Path(self.pa.app_root()), self.portable)
        for parts in (("piano", "scores"), ("guitar", "songs")):
            inner, outer = self.internal.joinpath(*parts), self.portable.joinpath(*parts)
            inner.mkdir(parents=True)
            self.assertEqual(Path(self.pa.resource_dir(*parts)), inner)
            outer.mkdir(parents=True)
            self.assertEqual(Path(self.pa.resource_dir(*parts)), outer)
        shutil.copyfile(ROOT / "piano/scores/twinkle.txt", self.portable / "piano/scores/twinkle.txt")
        self.assertIn(str(self.portable / "piano/scores/twinkle.txt"), self.guitar.songs_for("keys"))

    def test_portable_mapping_and_invalid_config(self):
        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.ga.print_mapping("1")
            self.assertIn("2 点快速校准", output.getvalue())
            self.assertNotIn("python guitar_auto.py", output.getvalue())
            for invalid in ({"pages": []}, {"screen": [100]}, {"pages": {"1": {"pos": [[1]]}}},
                            {"pages": {"1": {"pos": [["not a pixel", 2]]}}}):
                self.chords.write_text(json.dumps(invalid), encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.ga.load_chords()
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(launcher.self_check(), 1)

    def test_writable_portable_wins_over_saved_fallback(self):
        self.fallback.parent.mkdir(parents=True)
        self.fallback.write_text("{}", encoding="utf-8")
        self.assertEqual(Path(self.ga.resolve_chords_file()), self.chords)
        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)):
            data = {"pages": {}, "screen": [1920, 1080]}
            self.ga.save_chords(data)
            self.assertEqual(self.ga.load_chords(), data)
            self.assertEqual(self.fallback.read_text(encoding="utf-8"), "{}")

    def test_import_self_check_and_read_only_ops_never_probe_for_writes(self):
        self.fallback.parent.mkdir(parents=True)
        self.fallback.write_text('{"pages": {}}', encoding="utf-8")
        code = r"""
import os, sys
def forbid_write(event, args):
    if event == "open":
        path, mode, flags = args
        if flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_APPEND):
            raise AssertionError(f"unexpected write {path!r} {mode!r}")
    if event in ("os.mkdir", "os.remove", "os.rename", "tempfile.mkstemp"):
        raise AssertionError(f"unexpected {event}")
sys.addaudithook(forbid_write)
import launcher
assert launcher.main(["--self-check"]) == 0
ga = launcher.load_guis()[1].ga
ga.resolve_chords_file()
ga.load_chords()
ga.print_mapping("1")
assert ga.main(["guitar/songs/example.txt", "--dry-run"]) == 0
"""
        result = subprocess.run([self.python, "-B", "-c", code], cwd=ROOT, capture_output=True,
                                encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"), timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("离线自检通过", result.stdout)
        self.assertEqual(self.fallback.read_text(encoding="utf-8"), '{"pages": {}}')

    def deny_portable_write(self):
        real_write = self.pa.write_text_atomic

        def deny_portable(path, text):
            if Path(path) == self.chords:
                raise PermissionError("read only")
            real_write(path, text)

        return mock.patch.object(self.pa, "write_text_atomic", side_effect=deny_portable)

    def test_read_only_and_late_permission_denial(self):
        with mock.patch.object(os, "access", return_value=False):
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)
        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)), self.deny_portable_write():
            data = {"pages": {}, "screen": [1280, 720]}
            self.ga.save_chords(data)
            self.assertEqual(Path(self.ga.CHORDS_FILE), self.fallback)
            self.assertEqual(self.ga.load_chords(), data)
            self.assertEqual(json.loads(self.chords.read_text(encoding="utf-8")), {"pages": {}})
        with mock.patch.object(tempfile, "NamedTemporaryFile", side_effect=AssertionError):
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)
            self.chords.write_text('{"pages": {}, "screen": [800, 600]}', encoding="utf-8")
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.chords)

    def test_two_read_only_installations_keep_independent_calibrations(self):
        other = self.portable.parent / "另一份" / "guitar" / "chords.json"
        other.parent.mkdir(parents=True)
        other.write_bytes(self.chords.read_bytes())
        originals = {p: p.read_bytes() for p in (self.chords, other)}
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text('{"pages": {}, "screen": [900, 800]}', encoding="utf-8")
        legacy = self.legacy.read_bytes()
        paths = {}
        with mock.patch.object(self.ga, "CHORDS_FILE"), \
                mock.patch.object(os, "access", side_effect=lambda path, _: Path(path) not in (self.chords.parent, other)):
            for i, portable in enumerate(originals, 1):
                with mock.patch.object(sys, "executable", str(portable.parents[1] / "app.exe")):
                    self.ga.CHORDS_FILE = self.ga.resolve_chords_file()
                    self.assertEqual(self.ga.load_chords(), {"pages": {}})
                    self.ga.save_chords({"pages": {"1": {"pos": [[i, i]], "names": ["G"]}}})
                    paths[portable] = Path(self.ga.CHORDS_FILE)
                    self.assertEqual(paths[portable].parent, self.legacy.parent)
            self.assertNotEqual(*paths.values())
            for i, portable in enumerate(originals, 1):
                with mock.patch.object(sys, "executable", str(portable.parents[1] / "app.exe")):
                    self.ga.CHORDS_FILE = self.ga.resolve_chords_file()
                    self.assertEqual(Path(self.ga.CHORDS_FILE), paths[portable])
                    self.assertEqual(self.ga.page_slots(self.ga.load_chords(), "1"), [[i, i]])
                    self.assertEqual(portable.read_bytes(), originals[portable])
            self.assertEqual(self.legacy.read_bytes(), legacy)

    def test_legacy_fallback_must_match_and_is_never_overwritten(self):
        self.legacy.parent.mkdir(parents=True)
        saved = {"pages": {}, "screen": [800, 600], "_fallback_for": self.ga._file_version(self.chords)}
        self.legacy.write_text(json.dumps(saved), encoding="utf-8")
        with mock.patch.object(os, "access", return_value=False):
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.legacy)
            with mock.patch.object(self.ga, "CHORDS_FILE", str(self.legacy)):
                self.ga.save_chords({"pages": {}, "screen": [1280, 720]})
                self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)
                self.assertEqual(self.ga.load_chords()["screen"], [1280, 720])
            self.assertEqual(json.loads(self.legacy.read_text(encoding="utf-8")), saved)

    def test_missing_portable_file_and_first_save_denied(self):
        self.chords.unlink()
        data = {"pages": {}, "screen": [1280, 720]}
        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)), self.deny_portable_write():
            self.ga.save_chords(data)
            self.assertFalse(self.chords.exists())
            self.assertEqual(Path(self.ga.CHORDS_FILE), self.fallback)
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)
            self.assertEqual(self.ga.load_chords(), data)
            self.chords.write_text('{"pages": {}}', encoding="utf-8")
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.chords)


if __name__ == "__main__":
    unittest.main(verbosity=2)
