"""从仓库根目录运行 python tests/test_launcher.py，无需游戏或真实键鼠输入。"""

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import launcher  # noqa: E402


class LauncherTests(unittest.TestCase):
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
        for caption, result in (("钢琴", "piano"), ("吉他", "guitar")):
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
                self.assertEqual(set(buttons), {"钢琴", "吉他"})
                buttons[caption].invoke()

            with mock.patch.object(tk, "Tk", return_value=root), \
                    mock.patch.object(root, "deiconify"), \
                    mock.patch.object(root, "mainloop", side_effect=select):
                self.assertEqual(launcher.choose_instrument(), result)

    def test_instrument_startup_and_preview(self):
        piano, guitar = launcher.load_guis()
        for instrument, gui, title in (("piano", piano, "钢琴"), ("guitar", guitar, "吉他")):
            with self.subTest(instrument=instrument), tempfile.TemporaryDirectory() as tmp:
                root = tk.Tk()
                root.withdraw()
                real_app = gui.App
                created = []

                def build(window):
                    created.append(real_app(window))
                    return created[-1]

                try:
                    with mock.patch.dict(os.environ, LOCALAPPDATA=tmp), \
                            mock.patch.object(tk, "Tk", return_value=root), \
                            mock.patch.object(root, "mainloop"), \
                            mock.patch.object(gui, "App", side_effect=build), \
                            mock.patch.object(launcher, "choose_instrument", return_value=instrument):
                        self.assertEqual(launcher.main([]), 0)
                    self.assertIn(title, root.title())
                    self.assertEqual(len(created), 1)
                    app = created[0]
                    self.assertEqual(Path(app.recent_path).parent, Path(tmp, "nte-auto-music"))
                    if gui is guitar:
                        app.mode.set("chord")
                        app.on_mode_change()
                        app.path.set(str(Path(gui.SONGS, "example.txt")))
                    else:
                        app.path.set(os.path.join("scores", "twinkle.txt"))
                    with mock.patch.object(gui, "messagebox") as messages, \
                            mock.patch.object(guitar.ga, "CHORDS_FILE", str(Path(tmp, "chords.json"))):
                        app.preview()
                    self.assertFalse(messages.mock_calls)
                    root.update()
                    if gui is guitar:
                        app._drain_log()
                    self.assertIn("下扫" if gui is guitar else "音符 42 个", app.logbox.get("1.0", "end"))
                    self.assertFalse(app.playing)
                finally:
                    root.destroy()

    def test_self_check_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CI="true", PYTHONUTF8="1", LOCALAPPDATA=tmp)
            result = subprocess.run(
                [sys.executable, str(ROOT / "launcher.py"), "--self-check"],
                cwd=tmp, env=env, capture_output=True, encoding="utf-8", timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[OK]", result.stdout)
            self.assertEqual(list(Path(tmp).iterdir()), [])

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
        self.fallback = self.local / "nte-auto-music" / "chords.json"
        for patch in (
            mock.patch.dict(os.environ, LOCALAPPDATA=str(self.local)),
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(self.internal), create=True),
            mock.patch.object(sys, "executable", str(self.portable / "NTE-Auto-Music.exe")),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_source_ignores_bundle_paths(self):
        with mock.patch.object(sys, "frozen", False):
            self.assertEqual(Path(self.pa.app_root()), ROOT)
            self.assertEqual(Path(self.piano.SCORES), ROOT / "piano" / "scores")
            self.assertEqual(Path(self.guitar.SONGS), ROOT / "guitar" / "songs")
            self.assertEqual(Path(self.ga.resolve_chords_file()), ROOT / "guitar" / "chords.json")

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
            self.assertIn("校准本页", output.getvalue())
            self.assertNotIn("python guitar_auto.py", output.getvalue())
            self.chords.write_text('{"pages": []}', encoding="utf-8")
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

    def test_read_only_and_late_permission_denial(self):
        with mock.patch.object(os, "access", return_value=False):
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)
        real_write = self.pa.write_text_atomic

        def deny_portable(path, text):
            if Path(path) == self.chords:
                raise PermissionError("read only")
            real_write(path, text)

        with mock.patch.object(self.ga, "CHORDS_FILE", str(self.chords)), \
                mock.patch.object(self.pa, "write_text_atomic", side_effect=deny_portable):
            data = {"pages": {}, "screen": [1280, 720]}
            self.ga.save_chords(data)
            self.assertEqual(Path(self.ga.CHORDS_FILE), self.fallback)
            self.assertEqual(self.ga.load_chords(), data)
            self.assertEqual(json.loads(self.chords.read_text(encoding="utf-8")), {"pages": {}})
        with mock.patch.object(tempfile, "NamedTemporaryFile", side_effect=PermissionError):
            self.assertEqual(Path(self.ga.resolve_chords_file()), self.fallback)


if __name__ == "__main__":
    unittest.main(verbosity=2)
