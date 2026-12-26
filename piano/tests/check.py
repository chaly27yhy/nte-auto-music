# -*- coding: utf-8 -*-
"""解析器/键位映射的自动化验证。

运行：python tests/check.py
"""

import ctypes
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import piano_auto as pa  # noqa: E402
import input_desktop  # noqa: E402

FAIL = []


def check(name, ok, detail=""):
    if ok:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}  {detail}")
        FAIL.append(name)


def near(a, b, tol=2e-3):
    return abs(a - b) <= tol


def cmp_notes(got, want):
    """got: [(t, dur, note)]; want 同样结构。返回 (ok, 说明)"""
    got = sorted(got)
    want = sorted(want)
    if len(got) != len(want):
        return False, f"数量 {len(got)} != {len(want)}\n  got={got}\n  want={want}"
    for g, w in zip(got, want):
        if g[2] != w[2] or not near(g[0], w[0]) or not near(g[1], w[1]):
            return False, f"\n  got ={got}\n  want={want}"
    return True, ""


def t_basic():
    got = pa.read_midi(os.path.join(HERE, "basic.mid"))
    want = [
        (0.0, 0.5, 60),   # C4
        (0.5, 0.5, 62),   # D4
        (1.0, 1.0, 64),   # E4
        (2.0, 0.5, 60),   # 和弦 C4
        (2.0, 0.5, 64),   # 和弦 E4
        (2.0, 0.5, 67),   # 和弦 G4
        (2.5, 0.5, 72),   # C5
        (3.0, 0.5, 96),   # C7（解析层保留原音高，折叠在显示/按键层做）
        (0.0, 1.75, 69),  # A4
        (1.25, 0.5, 67),  # G4（running status）
    ]
    ok, msg = cmp_notes(got, want)
    check("basic.mid 音符与时长", ok, msg)


def t_tempo():
    got = pa.read_midi(os.path.join(HERE, "tempo_running.mid"))
    want = [
        (0.0, 0.25, 60),   # C4
        (0.0, 0.25, 64),   # E4
        (0.25, 1.0, 62),   # D4：tick 240..720 共 1 拍，变速后 1.0s
        (1.25, 0.5, 69),   # A4：tick 720..960，running status + vel=0 抬键
    ]
    ok, msg = cmp_notes(got, want)
    check("tempo_running.mid 变速/running status/vel=0 抬键", ok, msg)


def t_hanging():
    got = pa.read_midi(os.path.join(HERE, "hanging.mid"))
    want = [(0.0, 0.5, 60)]  # 只有 C4 被轨道末尾收尾，D4 零长度被丢
    ok, msg = cmp_notes(got, want)
    check("hanging.mid 结尾未抬键的收尾", ok, msg)


def t_tempo_track():
    got = pa.read_midi(os.path.join(HERE, "tempo_track.mid"))
    want = [
        (0.0, 0.5, 60),   # C4
        (0.5, 1.0, 62),   # D4 跨变速点，96 ticks @0.5 + 192 ticks @0.25 = 1.0s
    ]
    ok, msg = cmp_notes(got, want)
    check("tempo_track.mid 变速全在单独轨 + 轨名 meta", ok, msg)


def t_mixed_events():
    got = pa.read_midi(os.path.join(HERE, "mixed_events.mid"))
    want = [
        (0.0, 0.5, 60),   # C4，通道 0
        (1.0, 0.5, 64),   # E4，通道 2（打击乐被跳过，不影响计时）
    ]
    ok, msg = cmp_notes(got, want)
    check("mixed_events.mid sysex/控制器/通道 10 等混合事件", ok, msg)


def t_mapping():
    base = 48
    low = ["Z", "Shift+Z", "X", "Ctrl+C", "C", "V", "Shift+V", "B", "Shift+B", "N", "Ctrl+M", "M"]
    mid = ["A", "Shift+A", "S", "Ctrl+D", "D", "F", "Shift+F", "G", "Shift+G", "H", "Ctrl+J", "J"]
    high = ["Q", "Shift+Q", "W", "Ctrl+E", "E", "R", "Shift+R", "T", "Shift+T", "Y", "Ctrl+U", "U"]
    expect = low + mid + high
    got = []
    for i in range(36):
        letter, mod = pa.key_for(base + i, base)
        got.append((pa.MOD_PREFIX[mod] + letter))
    check("36 个半音的键位映射", got == expect, f"\n  got   ={got}\n  expect={expect}")

    # 超音域折叠
    check("C6 折叠回 C5", pa.fit_range(84, 48) == 72)
    check("C7 折叠回 C5", pa.fit_range(96, 48) == 72)
    check("C2 折叠回 C3", pa.fit_range(36, 48) == 48)


def t_score():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        path = Path(tmp, "score.txt")
        path.write_text(
            "# 整行注释\n"
            "tempo 120\n"
            "base 48\n"
            "#4:1 C5:1 -:1 5,;行内注释\n"
            "1'':2\n", encoding="utf-8"
        )
        notes, base = pa.read_score(path, 60)
    want = [
        # tempo 120 -> 0.5s/拍
        (0.0, 0.5, 54),    # #4 = base(48) + 6 = F#3（升号不被当注释）
        (0.5, 0.5, 72),    # C5
        (1.5, 0.5, 43),    # 5, = base - 12 + 7 = G2，前面有 1 拍休止
        (2.0, 1.0, 72),    # 1'' = base + 24 = 72
    ]
    ok, msg = cmp_notes(notes, want)
    check("简谱：#4 不被当成注释、; 行内注释、文件内 base", ok, msg)
    check("简谱 base 以文件为准", base == 48)


def t_actions():
    tl = [(0.0, 0.5, 60), (0.5, 0.5, 60)]  # 同一个键连续两次
    acts = pa.build_actions(tl, 48, 0.2, False)
    downs = [a for a in acts if a[2] == "down"]
    ups = [a for a in acts if a[2] == "up"]
    check("同一键连击：先抬再按", len(downs) == 2 and len(ups) == 2
          and ups[0][0] < downs[1][0],
          f"\n  {acts}")
    check("按住时长默认值生效", near(ups[0][0] - downs[0][0], 0.2))


def t_real_scores():
    for name, expect_n in (("twinkle.txt", 42), ("birthday.txt", 25),
                           ("ode_to_joy.txt", 30), ("jingle_bells.txt", 36)):
        path = os.path.join(os.path.dirname(HERE), "scores", name)
        if not os.path.exists(path):
            check(f"{name} 存在", False)
            continue
        notes, _base = pa.read_score(path, 48)
        check(f"{name} 音符数", len(notes) == expect_n, f"{len(notes)} != {expect_n}")
        check(f"{name} 无负时长", all(d > 0 for _t, d, _m in notes))


class _FakeSender:
    """记录按键序列以验证播放顺序，不发送实际输入。"""

    def __init__(self):
        self.seq = []

    def mod_on(self, m):
        self.seq.append(("mod_on", m))

    def mod_off(self, m):
        self.seq.append(("mod_off", m))

    def key_down(self, c):
        self.seq.append(("down", c))

    def key_up(self, c):
        self.seq.append(("up", c))


def t_mod_bleed():
    # 中音 #4（Shift+F）与中音 5（G）同时开始：G 不能带着 Shift 按下
    tl = [(0.0, 1.0, 66), (0.0, 0.5, 67)]
    acts = pa.build_actions(tl, 48, 0.08, True)
    fake = _FakeSender()
    pa.play(acts, 1000.0, 0.0, threading.Event(), fake)
    i_f = fake.seq.index(("down", "F"))
    i_g = fake.seq.index(("down", "G"))
    i_off = fake.seq.index(("mod_off", "shift"))
    check("升降号音之后接自然音：先松 Shift 再按自然键", i_f < i_off < i_g,
          f"\n  {fake.seq}")
    check("Shift+F 按下时 Shift 是扣着的",
          ("mod_on", "shift") in fake.seq[:i_f], f"\n  {fake.seq}")


def t_thin_chords():
    tl = [(0.0, 0.5, 60), (0.0, 0.5, 64), (0.0, 0.5, 67), (0.5, 0.5, 62)]
    th = pa.thin_chords(tl, 1)
    check("thin_chords 只留最高音", sorted(m for _t, _d, m in th) == [62, 67],
          f"{th}")
    th2 = pa.thin_chords(tl, 2)
    check("thin_chords 保留前 N 高", sorted(m for _t, _d, m in th2 if _t == 0)
          == [64, 67], f"{th2}")
    check("thin_chords 0 表示不限", pa.thin_chords(tl, 0) == tl)


def t_best_base():
    # 整首偏高：低音 1 应该抬到 C4(60) 才折叠最少
    tl = [(0.0, 0.5, 84), (0.5, 0.5, 86), (1.0, 0.5, 88), (1.5, 0.5, 91)]
    check("best_base 整首偏高时上移", pa.best_base(tl, 48) == 60,
          f"{pa.best_base(tl, 48)} != 60")
    # 整首偏低：下移到 C2(36)
    tl2 = [(0.0, 0.5, 36), (0.5, 0.5, 40), (1.0, 0.5, 43)]
    check("best_base 整首偏低时下移", pa.best_base(tl2, 60) == 36,
          f"{pa.best_base(tl2, 60)} != 36")
    # 本来就在音域内：不动（多个八度折叠数相同时取离 near 最近的）
    tl3 = [(0.0, 0.5, 50), (0.5, 0.5, 57)]
    check("best_base 音域合适时不变", pa.best_base(tl3, 48) == 48,
          f"{pa.best_base(tl3, 48)} != 48")


def t_duration():
    for seconds, expected in ((-1, "00:00"), (0, "00:00"), (9.9, "00:09"), (29 - 1e-12, "00:29"),
                              (60, "01:00"), (125.75, "02:05"), (6001, "100:01")):
        check(f"时长 {seconds} → {expected}", pa.format_duration(seconds) == expected)


def t_recent():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}), mock.patch.object(sys, "platform", "win32"):
            check("Windows 状态目录", pa.default_state_dir() == os.path.join(tmp, "nte-auto-music"))
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": ""}):
            check("状态目录回退", pa.default_state_dir() == os.path.expanduser("~/.nte-auto-music"))
        with mock.patch.object(sys, "platform", "linux"):
            check("非 Windows 状态目录", pa.default_state_dir() == os.path.expanduser("~/.nte-auto-music"))

        store = Path(tmp, "state", "recent.json")
        a, b, c = (os.path.join(tmp, f) for f in ("测试曲谱.txt", "Track.MID", "more.midi"))
        check("空记录读取不创建目录", pa.load_recent_scores(store) == [] and not store.parent.exists())
        pa.record_recent_score(store, os.path.relpath(a))
        pa.record_recent_score(store, b)
        result = pa.record_recent_score(store, os.path.join(tmp, ".", os.path.basename(a)))
        check("最近曲谱规范化、去重、置顶", result == [a, b] == pa.load_recent_scores(store))
        raw = store.read_text(encoding="utf-8")
        check("中文路径按 UTF-8 JSON 保存", "测试曲谱" in raw and json.loads(raw) == result)
        if os.name == "nt":
            alt = os.path.join(tmp, "track.mid")
            check("Windows 路径忽略大小写", pa.record_recent_score(store, alt) == [alt, a])
            pa.record_recent_score(store, a)
        check("写入截断", pa.record_recent_score(store, c, 2) == [c, a])
        check("读取截断", pa.load_recent_scores(store, 1) == [c] and pa.load_recent_scores(store, 0) == [])
        original = store.read_bytes()
        with mock.patch.object(pa.os, "replace", side_effect=PermissionError("locked")):
            try:
                pa.record_recent_score(store, b)
            except PermissionError:
                pass
        check("替换失败保留原文件且无临时文件", store.read_bytes() == original
              and list(store.parent.iterdir()) == [store])
        for raw in ("{", "{}", "null", "[1, false, null, \"  \"]"):
            store.write_text(raw, encoding="utf-8")
            check("无效记录安全回退", pa.load_recent_scores(store) == [])
        store.write_bytes(b"\xff")
        check("损坏记录可恢复", pa.record_recent_score(store, b) == [b])
        check("零上限不保留记录", pa.record_recent_score(store, c, 0) == []
              and pa.load_recent_scores(store) == [])


def t_windows():
    titles = pa.list_visible_windows()
    check("可见窗口类型、去空、去重", isinstance(titles, list)
          and all(isinstance(t, str) and t and t.strip() == t for t in titles)
          and len(titles) == len(set(titles)))
    with mock.patch.object(sys, "platform", "linux"):
        check("非 Windows 扫描安全返回", pa.list_visible_windows() == [])
    with mock.patch.object(pa, "_u32", side_effect=OSError):
        check("无法枚举窗口时返回空列表", pa.list_visible_windows() == [])
    if sys.platform == "win32":
        u = mock.Mock()
        names = {1: "  甲 ", 2: "隐藏", 3: "  ", 4: "乙", 5: "甲"}
        u.EnumWindows.side_effect = lambda cb, arg: all(cb(i, arg) for i in names)
        u.IsWindowVisible.side_effect = lambda hwnd: hwnd != 2
        with mock.patch.object(pa, "_u32", return_value=u), \
                mock.patch.object(pa, "_win_title", side_effect=lambda hwnd, _: names[hwnd]):
            check("窗口保序、剪空白、排除隐藏", pa.list_visible_windows() == ["甲", "乙"])
            check("同名窗口优先第一个", pa.find_window("甲") == 1)
        with mock.patch.object(pa, "_u32", return_value=u), \
                mock.patch.object(pa, "_win_title", side_effect=RuntimeError):
            check("枚举回调异常不跨越 Win32 边界", pa.list_visible_windows() == [])


def t_input_guard():
    for ci in ("true", "false"):
        with mock.patch.dict(os.environ, {"CI": ci}), \
                mock.patch.object(input_desktop.ctypes, "WinDLL", create=True, side_effect=OSError) as dll, \
                mock.patch("builtins.print") as output:
            try:
                input_desktop.require_desktop()
            except SystemExit as exc:
                assert exc.code == 0
            else:
                raise AssertionError("受限桌面未跳过")
        check(f"输入测试安全跳过（CI={ci}）", "SKIP" in str(output.call_args)
              and (ci != "true" or not dll.called))


def t_input_packets():
    """即使 CI 没有交互桌面，也验证实际发送器生成的 INPUT，不调用系统输入接口。"""
    user32 = mock.Mock()
    user32.MapVirtualKeyW.side_effect = lambda vk, _: {0x41: 0x1E, 0xA0: 0x2A}.get(vk, 0)
    packets = []

    def capture(count, pointer, size):
        assert count == 1 and size == ctypes.sizeof(pa.INPUT)
        inp = ctypes.cast(pointer, ctypes.POINTER(pa.INPUT)).contents
        assert inp.type == pa.INPUT_KEYBOARD
        packets.append((inp.ki.wVk, inp.ki.wScan, inp.ki.dwFlags))
        return 1

    user32.SendInput.side_effect = capture
    with mock.patch.object(ctypes, "WinDLL", create=True, return_value=user32):
        sender = pa.Sender()
        sender.mod_on("shift")
        sender.key_down("A")
        sender.release_all()
        scan = pa.KEYEVENTF_SCANCODE
        up = scan | pa.KEYEVENTF_KEYUP
        check("离线验证扫描码及松键顺序", packets == [
            (0xA0, 0x2A, scan), (0x41, 0x1E, scan), (0x41, 0x1E, up), (0xA0, 0x2A, up)])
        check("松键后不残留按下状态", not sender.held and not any(sender.mods.values()))
        sender = pa.Sender(mode="post", hwnd=123)
        sender.key_down("A")
        sender.key_up("A")
        check("离线验证窗口消息的扫描码和抬键标志", user32.PostMessageW.call_args_list == [
            mock.call(123, pa.WM_KEYDOWN, 0x41, 0x001E0001),
            mock.call(123, pa.WM_KEYUP, 0x41, 0xC01E0001)])


def t_progress():
    actions = pa.build_actions([(0.0, 1.0, 60), (1.0, 0.5, 61)], 48, 0.1, True)
    sender = _FakeSender()
    frames = []
    now = [0.0]

    def advance(target, stop_evt):
        assert not stop_evt.is_set()
        now[0] = max(now[0], target)

    with mock.patch.object(pa.time, "perf_counter", side_effect=lambda: now[0]), \
            mock.patch.object(pa, "_sleep_until", side_effect=advance):
        pa.play(actions, 2.0, 0.0, threading.Event(), sender,
                on_progress=lambda t, total: frames.append((t, total)))
        check("缩放后进度从零到最后一次抬键", frames[0] == (0.0, 0.75)
              and frames[-1] == (0.75, 0.75) and all(total == 0.75 for _, total in frames))
        check("长音间隔持续刷新，进度单调", 6 <= len(frames) <= 10 and frames == sorted(frames))
        reference = _FakeSender()
        pa.play(actions, 2.0, 0.0, threading.Event(), reference)
        check("回调不改变按键序列", reference.seq == sender.seq)
        broken = _FakeSender()
        pa.play(actions, 2.0, 0.0, threading.Event(), broken, on_progress=mock.Mock(side_effect=ValueError))
        check("回调异常不中断松键", broken.seq == sender.seq)
        empty = []
        pa.play([], 1, 0, threading.Event(), _FakeSender(),
                on_progress=lambda t, total: empty.append((t, total)))
        check("空曲谱进度为零", empty and set(empty) == {(0.0, 0.0)})

        stop = threading.Event()
        paused = _FakeSender()
        frames.clear()

        def cancel(t, total):
            frames.append((t, total))
            if t > 0:
                stop.set()

        pa.play([(5, 1, "down", "A", None)], 1, 0, stop, paused, on_progress=cancel)
        check("休止时停止，不补发按键或上报完成", not paused.seq and 0 < frames[-1][0] < 5)
        stop.clear()
        frames.clear()

        def two_rounds(t, total):
            frames.append((t, total))
            if sum(elapsed == total for elapsed, _ in frames) == 2:
                stop.set()

        pa.play(actions, 2.0, 0, stop, _FakeSender(), loop=True, on_progress=two_rounds)
        check("循环按轮复位", frames.count((0, 0.75)) == 2 and frames.count((0.75, 0.75)) == 2)


if __name__ == "__main__":
    print("== MIDI 解析 ==")
    t_basic()
    t_tempo()
    t_hanging()
    t_tempo_track()
    t_mixed_events()
    print("== 键位映射 ==")
    t_mapping()
    print("== 简谱解析 ==")
    t_score()
    t_real_scores()
    print("== 按键动作 ==")
    t_actions()
    t_mod_bleed()
    t_thin_chords()
    t_best_base()
    print("== 进度、曲谱记录和窗口 ==")
    t_duration()
    t_recent()
    t_windows()
    t_input_guard()
    t_input_packets()
    t_progress()
    print()
    if FAIL:
        print(f"失败 {len(FAIL)} 项: {FAIL}")
        sys.exit(1)
    print("[OK] 全部通过")
