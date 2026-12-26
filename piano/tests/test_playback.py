"""按键冲突、调度边界和前台绑定回归测试。不发送系统输入。"""

import contextlib
import io
import itertools
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import piano_auto as pa


class ScoreTests(unittest.TestCase):
    def score(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "校验.txt")
            path.write_text(text, encoding="utf-8")
            return pa.read_score(path, 48)

    def test_flat_degrees_and_pitch_names(self):
        for base in (36, 48, 60, 65):
            for degree, semi in pa.NATURAL_SEMI.items():
                for suffix, octaves in (("", 0), ("'", 1), (",", -1), ("''", 2)):
                    token = f"b{degree}{suffix}"
                    with self.subTest(base=base, token=token):
                        self.assertEqual(pa.token_to_midi(token, base), base + semi - 1 + 12 * octaves)
        for name, midi in {"B3": 59, "B7": 107, "Bb3": 58, "C#4": 61,
                           "B-1": 11, "b0": 23, "c4": 60, "F#5": 78}.items():
            self.assertEqual(pa.token_to_midi(name, 36), midi)
        notes, base = self.score("base 60\ntempo 120\nb3:1 b7:1 b3':1 b7,:1 Bb3:1")
        self.assertEqual(base, 60)
        self.assertEqual([n for _, _, n in notes], [63, 70, 75, 58, 58])

    def test_tempo_and_note_rest_durations(self):
        for invalid in ("0", "-1", "inf", "-inf", "NaN", "5e-324"):
            with self.subTest(tempo=invalid), self.assertRaises(ValueError):
                self.score(f"bpm {invalid}\n1")
        for invalid in ("-0.1", "nan", "inf", "-inf", "1e500"):
            for name in ("C4", "-", "rest"):
                with self.subTest(token=name, beats=invalid), self.assertRaises(ValueError):
                    self.score(f"{name}:{invalid}\n2:1")
        self.assertEqual(self.score("1:0 -:0 2:1")[0][-1], (0, 0.5, 50))
        with self.assertRaises(ValueError):
            self.score("tempo 30\n-:1e308")

    def test_invalid_cli_times_rejected_before_input(self):
        for option in ("speed", "hold", "humanize", "countdown", "limit", "probe"):
            cases = ("nan", "inf", "-1") + (("0",) if option in ("speed", "hold") else ())
            for value in cases:
                with self.subTest(option=option, value=value), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as result:
                    pa.parse_args(["--" + option, value])
                self.assertEqual(result.exception.code, 2)

    def test_invalid_events_rejected_before_first_key(self):
        for value in (float("nan"), float("inf"), -1.0, 0):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    pa.build_actions([(0, 1, 60)], 48, value, True)
                with self.assertRaises(ValueError):
                    list(pa.scheduled_events([], value, threading.Event()))
                if value == 0:
                    continue
                for start, length in ((0, value), (value, 1)):
                    with self.assertRaises(ValueError):
                        pa.build_actions([(start, length, 60)], 48, 0.1, False)
                sender = mock.Mock()
                with self.assertRaises(ValueError):
                    pa.play([(0, 1, "down", "A", None), (value, 0, "up", "A", None)],
                            1, 0, threading.Event(), sender)
                self.assertFalse(sender.mock_calls)
        with self.assertRaises(ValueError):
            list(pa.scheduled_events([(100,)], 5e-324, threading.Event()))

    def test_sleep_deadlines_and_cooperative_stop(self):
        for invalid in (float("inf"), float("-inf"), float("nan")):
            with self.assertRaises(ValueError):
                pa._sleep_until(invalid, threading.Event())
        stop = threading.Event()
        with mock.patch.object(pa.time, "perf_counter", return_value=0.0), \
                mock.patch.object(stop, "wait", side_effect=lambda _: stop.set()) as wait:
            pa._sleep_until(1e200, stop)
            wait.assert_called_once()
            self.assertLessEqual(wait.call_args.args[0], 0.1)
            pa._sleep_until(1e200, stop)
            wait.assert_called_once()


class KeyboardTests(unittest.TestCase):
    def actions(self, notes):
        actions = pa.build_actions(notes, 48, 0.1, True)
        held = {}
        for t, _, kind, key, mod in actions:
            if kind == "down":
                self.assertNotIn(key, held)
                held[key] = t, mod
            else:
                start, previous = held.pop(key)
                self.assertGreater(t, start)
                self.assertEqual(previous, mod)
        self.assertFalse(held)
        return actions

    def emit(self, notes):
        # 使用实际 Sender 的 held/mods 管理，仅替换 Win32 发送接口。
        sender = pa.Sender.__new__(pa.Sender)
        sender.held = set()
        sender.mods = {"shift": False, "ctrl": False}
        trace = []

        def record(name, up):
            mods = [key for key, held in sender.mods.items() if held]
            self.assertLessEqual(len(mods), 1)
            if name in sender.mods and not up:
                self.assertFalse(mods, "任何时刻只允许一种修饰键")
            trace.append((name, up, mods[0] if mods else None))

        sender._emit = record
        with mock.patch.object(pa, "_sleep_until"):
            pa.play(self.actions(notes), 1000, 0, threading.Event(), sender)
        self.assertFalse(sender.held)
        self.assertFalse(any(sender.mods.values()))
        return trace

    def test_identical_and_conflicting_retrigger(self):
        notes = [(0.3, 1, 60), (0, 1, 60), (0.2, 2, 61), (0.1, 1, 60)]
        actions = self.actions(notes)
        self.assertEqual([a[2] for a in actions], ["down", "up"] * 4)
        self.assertEqual([a[4] for a in actions[::2]], [None, None, "shift", None])
        self.assertTrue(all(up[0] < down[0] for up, down in zip(actions[1::2], actions[2::2])))
        self.assertEqual(len(self.actions([(0, 1, 60), (0.00001, 1, 61)])), 4)

    def test_simultaneous_conflicts_are_deterministic(self):
        for pitches, expected in (((60, 61, 61), "shift"), ((63, 64, 64), None)):
            notes = [(0, duration, m) for duration, m in enumerate(pitches, 1)]
            for perm in itertools.permutations(notes):
                self.assertEqual(self.actions(perm), [(0, 1, "down", "A" if expected else "D", expected),
                                                     (3, 0, "up", "A" if expected else "D", expected)])
        self.assertEqual(self.actions([(0, 0.25, 48), (0, 1.25, 36)])[-1][0], 1.25)

    def test_all_chord_modifier_orders(self):
        for order in itertools.permutations([61, 63, 67]):
            trace = self.emit([(0, 1, midi) for midi in order])
            down = [(name, mod) for name, up, mod in trace if not up and name.isupper()]
            self.assertEqual(down, [pa.key_for(m, 48) for m in order])

    def test_shared_modifier_and_restoration(self):
        for pair, mod in (((61, 66), "shift"), ((63, 70), "ctrl")):
            trace = self.emit([(0, 2, pair[0]), (0.2, 0.4, pair[1])])
            self.assertEqual([up for name, up, _ in trace if name == mod], [False, True])
            self.assertEqual(trace[-1], (mod, True, mod))
        trace = self.emit([(0, 2, 61), (0.2, 0.4, 63)])
        self.assertIn(("A", True, "shift"), trace)
        self.assertIn(("D", True, "ctrl"), trace)

    def test_post_binds_checked_foreground_and_stops_on_same_title(self):
        args = pa.parse_args(["--post", "--window", "游戏", "--countdown", "0"])
        sender = mock.Mock()
        with mock.patch.object(pa, "start_panic"), mock.patch.object(pa, "_win_title", return_value="游戏"), \
                mock.patch.object(pa, "find_window", side_effect=AssertionError("不能二次枚举")), \
                mock.patch.object(pa, "foreground_hwnd", side_effect=[101, 101, 101, 202]), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = pa.play_keyboard_cli(args, [(0, 1, "down", "A", None), (0, 1, "down", "D", None)],
                                      sender_class=sender)
        self.assertEqual(rc, 1)
        sender.assert_called_once_with(scancode=True, mode="post", hwnd=101)
        sender.return_value.key_down.assert_called_once_with("A")
        sender.return_value.release_all.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
