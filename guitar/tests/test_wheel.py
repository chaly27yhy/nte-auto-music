"""圆盘时序、键盘模式、MIDI 和窗口保护。不操作真实键鼠。"""

import contextlib
import io
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import gui

ga, gk, pa = gui.ga, gui.gk, gui.pa


class WheelTests(unittest.TestCase):
    def test_strum_required_even_after_rounding_or_limit(self):
        with self.assertRaisesRegex(ValueError, "休止"):
            ga.parse_sheet("pattern ----\nG:4")
        for sheet in (ga.Sheet(pattern="--", blocks=[("G", 4, "1")]),
                      ga.parse_sheet("G:0"), ga.parse_sheet("G:0.001"),
                      ga.parse_sheet("pattern ---D\npage 2\nC7:1")):
            with self.subTest(blocks=sheet.blocks), self.assertRaisesRegex(ValueError, "扫弦"):
                ga.build_events(sheet, start_page="1")
        with self.assertRaisesRegex(ValueError, "总时长"):
            ga.check_strums([(0, "move", "G"), (0, "down", "G")], 1)
        song = str(HERE.parent / "songs" / "example.txt")
        with mock.patch.object(ga, "load_chords", side_effect=AssertionError), \
                mock.patch.object(pa, "start_panic", side_effect=AssertionError):
            for options in (["--dry-run"], ["--window", "游戏"], ["--window", "游戏", "--page", "2"]):
                with self.subTest(options=options), contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(ga.main([song, "--limit", "0.001", "--loop", *options]), 1)
                    self.assertIn("没有扫弦动作", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ga.main([song, "--limit", "0.05", "--loop", "--dry-run"]), 0)

    def test_limit_rechecked_after_loop_page_change(self):
        song = str(HERE.parent / "songs" / "example.txt")
        data = {"pages": {"1": {"pos": [[i, i] for i in range(6)]}}}
        with mock.patch.object(ga, "load_chords", return_value=data), \
                mock.patch.object(pa, "start_panic"), mock.patch.object(ga, "GuitarSender") as factory, \
                mock.patch.object(ga.cli_common, "playback_target", return_value=(77, mock.Mock())), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            sender = factory.return_value
            sender.page = 2  # 下一轮的翻页会把首扫推到截取范围以外。
            sender.play_events.side_effect = [None, AssertionError("不应进入无扫弦的下一轮")]
            rc = ga.main([song, "--limit", "0.1", "--loop", "--window", "游戏", "--countdown", "0"])
            self.assertEqual(rc, 1)
            self.assertIn("没有扫弦动作", out.getvalue())
            sender.play_events.assert_called_once()

    def test_page_and_mode_validation(self):
        for mode, pages in (("chord", ga.CHORD_PAGES), ("fret", ga.FRET_PAGES)):
            for page, names in pages.items():
                for name in set(names):
                    sheet = ga.parse_sheet(f"mode {mode}\npage {page}\n{name}:4")
                    self.assertEqual(ga.build_events(sheet)[0], (0, "move", name))
            for invalid in ("0", "-1", "1.0", "xx", str(len(pages) + 1)):
                with self.subTest(mode=mode, page=invalid), self.assertRaisesRegex(ValueError, "页码"):
                    ga.parse_sheet(f"mode {mode}\npage {invalid}\npage 1\n{pages['1'][0]}:4")
            with self.assertRaisesRegex(ValueError, "页码"):
                ga.build_events(sheet, start_page="99")
        for text in ("page 1\nC7:4", "mode fret\npage 2\nV:1", "mode fret\npage 4\nZero:1",
                     "page 4\nC9:4", "page 2\nG:4", "page 2\nbad:4"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "行.*不属于第"):
                ga.parse_sheet(text)
        with self.assertRaisesRegex(ValueError, "不属于"):
            ga.build_events(ga.Sheet(blocks=[("C7", 4, "1")]))
        self.assertEqual(ga.parse_sheet("page 5\nmode fret\nZero:1").blocks, [("Zero", 1, "5")])

    def test_selected_mode_applies_before_validation_without_mode_header(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder, "品格.txt")
            path.write_text("page 5\nZero:4", encoding="utf-8")
            self.assertEqual(ga.main([str(path), "--mode", "fret", "--dry-run"]), 0)
            self.assertEqual(ga.main([str(path), "--mode", "chord", "--dry-run"]), 1)
            sheet = gui.App._load_wheel_sheet(None, str(path), "fret")
            self.assertEqual((sheet.mode, sheet.page), ("fret", "5"))
            path.write_text("mode chord\npage 2\nC7:4", encoding="utf-8")
            self.assertEqual(ga.read_sheet(path, default_mode="fret").mode, "chord")

    def test_invalid_start_page_rejected_before_midi_export(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(ga, "midi_to_sheet", side_effect=AssertionError):
            dest = Path(folder, "保留.txt")
            dest.write_text("保留", encoding="utf-8")
            rc = ga.main(["test.mid", "--page", "5", "--to-sheet", str(dest), "--dry-run"])
            self.assertEqual(rc, 1)
            self.assertEqual(dest.read_text(encoding="utf-8"), "保留")

    def test_invalid_times(self):
        for number in (0, -0.1, float("inf"), float("-inf"), float("nan")):
            with self.subTest(value=number):
                with self.assertRaises(ValueError):
                    ga.parse_sheet(f"tempo {number}\nG:4")
                with self.assertRaises(ValueError):
                    ga.build_events(ga.Sheet(tempo=number, blocks=[("G", 4, "1")]))
                with self.assertRaises(ValueError):
                    ga.GuitarSender({}, click_hold=number)
                with self.assertRaises(ValueError):
                    gk.build_actions([(0, 1, 48)], number)
                if number == 0:
                    continue
                with self.assertRaises(ValueError):
                    ga.parse_sheet(f"G:{number}")
                with self.assertRaises(ValueError):
                    ga.build_events(ga.Sheet(blocks=[("G", number, "1")]))
                for field in ("speed", "hover", "switch_lead", "click_hold"):
                    with self.assertRaises(ValueError):
                        ga.build_events(ga.parse_sheet("G:4"), **{field: number})
        self.assertEqual(ga.build_events(ga.parse_sheet("G:0\nC:4"))[0][2], "C")
        with self.assertRaises(ValueError):
            ga.build_events(ga.parse_sheet("G:1e300"))
        for module, option in ((ga, "--click-hold"), (ga, "--speed"), (ga, "--hover"),
                               (ga, "--switch-lead"), (gk, "--speed"), (gk, "--hold")):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                module.main(["--dry-run", option, "nan"])

    def test_multi_page_wall_clock_and_hover_at_all_speeds(self):
        for mode, first, last, page in (("chord", "G", "Dm", 4), ("fret", "I", "Zero", 5)):
            sheet = ga.parse_sheet(f"mode {mode}\ntempo 240\npattern DUDUDUDU\npage 1\n"
                                   f"{first}:4\npage {page}\n{last}:4\npage 1\n{first}:4")
            for speed in (0.35, 1, 3):
                for hover in (0, 0.05, 0.6):
                    events = ga.build_events(sheet, hover, switch_lead=0.01, start_page=page, speed=speed)
                    with self.subTest(mode=mode, speed=speed, hover=hover):
                        self.assertEqual([v for _, k, v in events if k == "switch"], ["1", str(page), "1"])
                        self.assertEqual(len(events), 30)
                        self.assertEqual(events, sorted(events, key=lambda e: e[0]))
                        last_strum = None
                        for i, (t, kind, name) in enumerate(events):
                            if kind == "switch":
                                if last_strum is not None:
                                    self.assertGreater(t, last_strum)
                                move = events[i + 1]
                                self.assertEqual(move[1], "move")
                                self.assertGreaterEqual((move[0] - t) / speed + 1e-9, (page - 1) * 0.19)
                            elif kind == "move":
                                if last_strum is not None:
                                    self.assertGreater(t, last_strum)
                                self.assertEqual(events[i + 1][2], name)
                                self.assertGreaterEqual((events[i + 1][0] - t) / speed + 1e-9,
                                                        max(0.01, hover))
                            else:
                                last_strum = t

    def test_oversized_hover_never_reorders_previous_strum(self):
        events = ga.build_events(ga.parse_sheet("tempo 200\npattern DDDD\nG:1 C:1 D:1"), hover=1.5)
        self.assertEqual([event[1:] for event in events],
                         [(kind, name) for name in ("G", "C", "D") for kind in ("move", "down")])
        self.assertTrue(all(a[0] < b[0] for a, b in zip(events, events[1:])))

    def test_guard_interrupts_compound_flip_in_both_directions(self):
        for page, target, key, actual in ((1, "4", "T", 2), (4, "1", "R", 3)):
            wheel = ga.GuitarSender({}, page=page)
            calls = []

            def guard():
                if calls:
                    raise RuntimeError("前台窗口已切换")

            with mock.patch.object(wheel, "_tap", side_effect=calls.append), self.assertRaises(RuntimeError):
                wheel.play_events([(0, "switch", target)], 1, threading.Event(), guard)
            self.assertEqual(calls, [key])
            self.assertEqual(wheel.page, actual)

    def test_actual_hover_after_late_move_and_cancel(self):
        sender = ga.GuitarSender({"G": [10, 20]}, hover=0.12)
        now = [0.0]
        stop = threading.Event()
        moves, clicks = [], []

        def late_move(*args):
            now[0] += 0.4
            moves.append(now[0])

        def advance(t, event):
            now[0] = max(t, now[0])
            if len(moves) == 2 and now[0] >= moves[-1] + 0.12:
                event.set()

        with mock.patch.object(ga.time, "perf_counter", side_effect=lambda: now[0]), \
                mock.patch.object(pa, "_sleep_until", side_effect=advance), \
                mock.patch.object(ga, "set_cursor", side_effect=late_move), \
                mock.patch.object(ga, "cursor_pos", return_value=(10, 20)), \
                mock.patch.object(sender, "_click", side_effect=lambda d: clicks.append((d, now[0]))):
            for _ in range(2):
                sender.play_events([(0, "move", "G"), (0.05, "down", "G")], 2, stop)
        self.assertTrue(stop.is_set())
        self.assertEqual([d for d, _ in clicks], ["up", "down", "up"])
        self.assertAlmostEqual(clicks[1][1] - moves[0], 0.12)

    def test_invalid_cli_page_does_not_reach_input(self):
        song = str(HERE.parent / "songs" / "example.txt")
        with mock.patch.object(pa, "start_panic", side_effect=AssertionError), \
                mock.patch.object(ga, "cursor_pos", side_effect=AssertionError), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            for argv in ([song, "--page", "5", "--dry-run"], ["--mapping", "0"],
                         ["--click-test", "C9", "--page", "1", "--window", "游戏"], ["--calibrate", "7"]):
                self.assertEqual(ga.main(argv), 1)
        self.assertIn("页码", output.getvalue())
        self.assertIn("不属于", output.getvalue())


class KeyTests(unittest.TestCase):
    def test_limit_for_preview_and_playback(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pa, "play_keyboard_cli", return_value=0) as play:
            path = Path(tmp, "音符.txt")
            path.write_text("tempo 60\nC3:1 D3:1 E3:1", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(gk.main([str(path), "--limit", "0.6", "--dry-run"]), 0)
                play.assert_not_called()
                self.assertIn("MIDI 48 C3", out.getvalue())
                self.assertIn("面板 C4", out.getvalue())
                self.assertNotIn("MIDI 50", out.getvalue())
                self.assertEqual(gk.main([str(path), "--limit", "0.6", "--window", "游戏"]), 0)
                self.assertEqual([a[3] for a in play.call_args.args[1]], ["L", "L"])
                path.write_text("-:5 C3:1", encoding="utf-8")
                self.assertEqual(gk.main([str(path), "--limit", "0.1", "--window", "游戏"]), 1)
                play.assert_called_once()

    def test_key_test_normalization_and_whitelist(self):
        with mock.patch.object(pa, "play_keyboard_cli", return_value=0) as play, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for value, key in (("l", "L"), ("L", "L"), ("Return", "\r"), ("eNtEr", "\r"), (";", ";")):
                self.assertEqual(gk.main(["--key-test", value, "--window", "游戏"]), 0)
                self.assertEqual([a[3] for a in play.call_args.args[1]], [key, key])
            for bad in ("Z", "", "AA"):
                with self.assertRaises(SystemExit):
                    gk.main(["--key-test", bad, "--window", "游戏"])
            self.assertEqual(play.call_count, 5)

    def test_simultaneous_and_folded_collisions(self):
        notes = [(0, 0.1, 48), (0, 1, 36), (0, 0.5, 48)]
        self.assertEqual(gk.build_actions(notes, sustain=True),
                         [(0, 1, "down", "L", None), (1, 0, "up", "L", None)])
        actions = gk.build_actions(notes + [(0.0005, 1, 48)], sustain=True)
        self.assertEqual([a[2] for a in actions], ["down", "up", "down", "up"])
        self.assertTrue(all(a[0] < b[0] for a, b in zip(actions, actions[1:])))

    def test_ambiguous_note_names_and_explicit_wheel_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "音名.txt")
            for name in ("C7", "G7", "C9", "C5", "D5", "G5", "A5"):
                for extra in ("", " D4:1", "\n1:1"):
                    path.write_text("tempo 100\n" + name + ":1" + extra, encoding="utf-8")
                    self.assertTrue(gui.matches_mode(str(path), "keys"))
                    self.assertNotEqual(gui._text_mode(path), "chord")
                    if extra:
                        self.assertFalse(gui.matches_mode(str(path), "chord"))
                path.write_text(f"page {ga.CHORD_PAGE_OF[name]}\n{name}:4", encoding="utf-8")
                self.assertEqual(gui._text_mode(path), "chord")


class MidiTests(unittest.TestCase):
    @staticmethod
    def write_midi(path, bpm, ticks, *, change=False):
        def event(delta, data):
            prefix = [delta & 127]
            while delta > 127:
                delta >>= 7
                prefix.insert(0, 128 | (delta & 127))
            return bytes(prefix) + data

        us = round(60_000_000 / bpm) if bpm else 0
        body = event(0, b"\xff\x51\x03" + us.to_bytes(3, "big"))
        body += event(0, b"\x90\x3c\x40")
        if change:
            body += event(1920, b"\xff\x51\x03" + (1_000_000).to_bytes(3, "big"))
            ticks -= 1920
        body += event(ticks, b"\x80\x3c\x00") + b"\0\xff\x2f\0"
        path.write_bytes(struct.pack(">4sIHHH4sI", b"MThd", 6, 0, 1, 480, b"MTrk", len(body)) + body)

    def test_exact_bar_boundaries_including_tempo_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, dest = Path(tmp, "测试.mid"), Path(tmp, "导出.txt")
            for bpm in (84, 110, 120):
                for change in (False, True):
                    for offset in (-1, 0, 1):
                        with self.subTest(bpm=bpm, change=change, offset=offset):
                            self.write_midi(path, bpm, 1920 * 20 + offset, change=change)
                            expected = 20 + int(offset > 0)
                            self.assertEqual(gui.export_chord_sheet(path, dest), expected)
                            sheet = ga.read_sheet(dest)
                            self.assertEqual(len(sheet.blocks), expected)
                            self.assertAlmostEqual(sheet.tempo, bpm, places=2)
            self.write_midi(path, 0, 1920)
            for read in (ga.midi_to_sheet, pa.read_midi):
                with self.assertRaises(ValueError):
                    read(path)

    def test_power_and_added_ninth_chords_without_overfitting_triads(self):
        for name in ("C5", "D5", "G5", "A5", "Cadd9", "C", "G", "D", "Am", "C9", "Cmaj9", "Cmaj7"):
            weights = dict.fromkeys(ga.CHORD_TONES[name], 1)
            with self.subTest(name=name):
                self.assertEqual(ga._best_chord(weights), name)
                self.assertEqual(ga._best_chord(weights, ga.CHORD_BASS[name]), name)
        self.assertEqual(ga._best_chord({7: 1, 11: 1, 2: 1}, 11), "G/B")


if __name__ == "__main__":
    unittest.main(verbosity=2)
