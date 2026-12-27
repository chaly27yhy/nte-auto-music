# -*- coding: utf-8 -*-
"""guitar_auto 的页面/模式测试：和弦页、品格页、坐标迁移。"""

import ctypes
import json
import os
import sys
import tempfile
import threading
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import guitar_auto as ga


def t_pages():
    data = {"pages": {"1": {"names": ["G", "Am", "Bm", "C", "D", "Em"],
                            "pos": [[1, 1], [2, 2], [3, 3], [4, 4], [5, 5], [6, 6]]}}}
    c = ga.coords_for(data, "1", "chord")
    assert c["G"] == [1, 1] and c["Am"] == [2, 2] and c["Em"] == [6, 6], c
    # 所有页共用一个扇区坐标，跨页的名字也能直接查到（第 2 页上方 = Cmaj7）
    assert c["Cmaj7"] == [1, 1] and c["Cm9"] == [6, 6], c
    f = ga.coords_for(data, "1", "fret")
    assert f["I"] == [1, 1] and f["IV"] == [4, 4] and f["VI"] == [6, 6], f
    assert f["VII"] == [1, 1] and f["XXIV"] == [6, 6] and f["Zero"] == [1, 1], f


def t_calibration_warnings():
    xy = [[i, i + 1] for i in range(6)]
    data = {"screen": [1920, 1080], "pages": {
        "1": {"pos": xy}, "2": {"pos": xy.copy()}, "3": {"pos": [None] * 6}}}
    with mock.patch.object(ga, "screen_size", return_value=[1920, 1080]):
        assert ga.calibrated_pages(data) == ["1", "2"]
        assert not ga.calibration_warnings(data, "1", ["1", "2", "3"])
        data["pages"]["2"]["pos"][3] = xy[0]
        assert not ga.calibration_warnings(data, "1", ["1"])
        for start, used in (("1", ["1", "2"]), ("2", ["3"])):
            warnings = ga.calibration_warnings(data, start, used)
            assert len(warnings) == 1 and "第 2 页" in warnings[0] and "坐标重复" in warnings[0]
    print("校准告警仅检查实际使用页，跨页复用不误报 OK")


def t_recalibrate_one_page():
    old = {"screen": [1280, 720], "pages": {"1": {"pos": [[1, 2]]}}}
    with mock.patch.object(ga, "load_chords", return_value=old), \
            mock.patch.object(ga, "save_chords") as save, \
            mock.patch.object(ga, "screen_size", return_value=[1920, 1080]), \
            mock.patch.object(ga, "cursor_pos", side_effect=[(i, i + 1) for i in range(6)]), \
            mock.patch.object(ga.time, "sleep"), mock.patch.object(ga, "_beep"), mock.patch("builtins.print"):
        ga.calibrate("2")
        data = save.call_args.args[0]
        assert not ga.calibration_warnings(data, "2", ["2"])
        warnings = ga.calibration_warnings(data, "2", ["1", "2"])
        assert len(warnings) == 1 and "第 1 页" in warnings[0] and "1280×720" in warnings[0]
    print("单页重新校准保留其余页的分辨率 OK")


def t_legacy():
    old = {"pages": {"1": {"G": [10, 20], "Em": [30, 40], "Am": [50, 60],
                           "D": [70, 80], "Bm": [90, 100], "C": [110, 120]}}}
    fd, path = tempfile.mkstemp(suffix=".json", dir=HERE)
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(old, f)
    backup = ga.CHORDS_FILE
    ga.CHORDS_FILE = path
    try:
        data = ga.load_chords()
        pos = data["pages"]["1"]["pos"]
        assert pos[0] == [10, 20], pos      # G 正上方
        assert pos[1] == [50, 60], pos      # Am 右上
        assert pos[2] == [90, 100], pos     # Bm 右下
        assert pos[3] == [110, 120], pos    # C 正下方
        assert pos[4] == [70, 80], pos      # D 左下
        assert pos[5] == [30, 40], pos      # Em 左上
        c = ga.coords_for(data, "1", "chord")
        assert c["Em"] == [30, 40], c
    finally:
        ga.CHORDS_FILE = backup
        os.unlink(path)


def t_sheet():
    sheet = ga.parse_sheet("mode fret\ntempo 100\npattern D-DU-UDU\npage 2\nVII:4\nVIII:4\n")
    assert sheet.mode == "fret" and str(sheet.page) == "2"
    assert sheet.blocks[0][2] == "2", sheet.blocks
    events = ga.build_events(sheet, hover=0.05)
    moves = [v for _t, k, v in events if k == "move"]
    assert moves == ["VII", "VIII"], moves


def t_crosspage():
    sheet = ga.parse_sheet(
        "tempo 60\npattern D-DU-UDU\npage 1\nG:4\npage 2\nCmaj7:4\npage 1\nD:4\n"
    )
    assert sheet.page == "1"
    assert [p for _n, _b, p in sheet.blocks] == ["1", "2", "1"], sheet.blocks
    ev = ga.build_events(sheet, hover=0.05, switch_lead=0.45)
    switches = [(t, v) for t, k, v in ev if k == "switch"]
    assert [v for _t, v in switches] == ["2", "1"], switches
    # 上一小节最后一个音在 3.5s，翻页取 max(小节-0.45, 最后音+0.06) = 3.56s
    assert abs(switches[0][0] - 3.56) < 1e-6, switches
    moves = [v for _t, k, v in ev if k == "move"]
    assert moves == ["G", "Cmaj7", "D"], moves
    # 翻页后的第一个扫弦必须在翻页和移动之后
    first_after = min(t for t, k, _v in ev if k in ("down", "up") and t >= 4.0)
    assert first_after >= switches[0][0] + 0.2, (first_after, switches[0][0])
    # 起始页可以被 start_page 覆盖（游戏当前不在谱子第一页时）
    ev2 = ga.build_events(sheet, start_page="2")
    assert [v for _t, k, v in ev2 if k == "switch"] == ["1", "2", "1"], ev2
    assert ev2[0][0] == 0.0 and ev2[0][1] == "switch", ev2[0]


def t_switch_exec():
    """验证翻页、移动和点击的调用顺序，不发送实际输入。"""
    calls = {"tap": [], "click": [], "move": []}

    class Fake(ga.GuitarSender):
        def _tap(self, key, hold=0.05, gap=0.14):
            calls["tap"].append(key)

        def _click(self, direction):
            calls["click"].append(direction)

    with mock.patch.object(ga, "set_cursor", side_effect=lambda x, y: calls["move"].append((x, y))), \
            mock.patch.object(ga, "cursor_pos", return_value=(11, 22)):
        s = Fake({"G": (11, 22)}, page="1")
        ev = [(0.00, "switch", "2"), (0.01, "move", "G"),
              (0.02, "down", "G"), (0.03, "up", "G"), (0.04, "switch", "1")]
        s.play_events(ev, 1.0, threading.Event())
    assert calls["tap"] == ["T", "R"], calls
    assert calls["move"] == [(11, 22)], calls
    assert calls["click"] == ["up", "down", "up"], calls
    assert s.page == 1, s.page

    # 6 扇区圆盘：左键点扇区静默选区 -> 移回内圈中心再扫弦
    pts = ga.estimate_wheel((0, 0, 2560, 1600))
    center = tuple(ga.wheel_center(pts))
    coords = dict(zip(ga.CHORD_PAGES["1"], pts))
    trace = []
    pos = [None]

    class WheelFake(ga.GuitarSender):
        def _click(self, direction):
            trace.append(("click", direction, pos[0]))

    def do_move(x, y):
        pos[0] = (x, y)
        trace.append(("move", (x, y)))

    with mock.patch.object(ga, "set_cursor", side_effect=do_move), \
            mock.patch.object(ga, "cursor_pos", side_effect=lambda: pos[0]), \
            mock.patch.object(ga.pa, "_sleep_until"):
        WheelFake(coords, page="1").play_events(
            [(0, "move", "Am"), (0.05, "down", "Am"), (0.1, "up", "Am")], 1.0, threading.Event())
    am = tuple(coords["Am"])
    assert trace == [
        ("move", am), ("click", "up", am), ("move", center),
        ("click", "down", center), ("click", "up", center),
    ], trace


def t_mouse_packets():
    """模拟 user32，CI 也可验证实际鼠标事件结构与左右键顺序。"""
    packets = []

    def capture(count, pointer, size):
        assert count == 1 and size == ctypes.sizeof(ga.pa.INPUT)
        inp = ctypes.cast(pointer, ctypes.POINTER(ga.pa.INPUT)).contents
        assert inp.type == 0
        packets.append((inp.mi.dx, inp.mi.dy, inp.mi.dwFlags))
        return 1

    with mock.patch.object(ga, "USER32") as u, mock.patch.object(ga, "cursor_pos", return_value=(800, 600)):
        u.SendInput.side_effect = capture
        u.GetSystemMetrics.side_effect = {76: 0, 77: 0, 78: 801, 79: 601}.__getitem__
        sender = ga.GuitarSender({"G": (800, 600)}, click_hold=0.001)
        sender.play_events([(0, "move", "G"), (0, "down", "G"), (0, "up", "G")],
                           1, threading.Event(), on_progress=lambda *_: None)
        u.SetCursorPos.assert_not_called()
    move = ga.MOUSEEVENTF_MOVE | ga.MOUSEEVENTF_ABSOLUTE | ga.MOUSEEVENTF_VIRTUALDESK
    assert packets == [(0xFFFF, 0xFFFF, move),
                       (0, 0, ga.MOUSEEVENTF_LEFTDOWN), (0, 0, ga.MOUSEEVENTF_LEFTUP),
                       (0, 0, ga.MOUSEEVENTF_RIGHTDOWN), (0, 0, ga.MOUSEEVENTF_RIGHTUP),
                       (0, 0, ga.MOUSEEVENTF_LEFTDOWN), (0, 0, ga.MOUSEEVENTF_LEFTUP)], packets
    print("鼠标坐标和扫弦输入结构离线验证 OK")


def t_progress():
    sender = ga.GuitarSender({"G": (11, 22)}, page="1")
    events = [(0, "move", "G"), (0.4, "down", "G"), (1.0, "up", "G")]
    frames = []
    now = [0.0]

    def advance(target, stop_evt):
        assert not stop_evt.is_set()
        now[0] = max(now[0], target)

    with mock.patch.object(ga, "set_cursor") as move, mock.patch.object(sender, "_click") as click, \
            mock.patch.object(ga, "cursor_pos", return_value=(11, 22)), \
            mock.patch.object(ga.pa.time, "perf_counter", side_effect=lambda: now[0]), \
            mock.patch.object(ga.pa, "_sleep_until", side_effect=advance):
        sender.play_events(events, 2, threading.Event(), on_progress=lambda t, end: frames.append((t, end)))
        move.assert_called_once_with(11, 22)
        assert click.call_args_list == [mock.call("up"), mock.call("down"), mock.call("up")]
        assert frames[0] == (0, 0.5) and frames[-1] == (0.5, 0.5), frames
        assert len(frames) > 2 and frames == sorted(frames) and all(end == 0.5 for _, end in frames)
        sender.play_events(events, 2, threading.Event(), on_progress=mock.Mock(side_effect=RuntimeError))
        assert click.call_count == 6
        frames.clear()
        sender.play_events([], 1, threading.Event(), on_progress=lambda t, end: frames.append((t, end)))
        assert frames and set(frames) == {(0, 0)}
        stop = threading.Event()
        frames.clear()

        def cancel(t, end):
            frames.append((t, end))
            if t > 0:
                stop.set()

        sender.play_events(events, 2, stop, on_progress=cancel)
        assert click.call_count == 7 and 0 < frames[-1][0] < 0.5, frames
    print("圆盘进度、速度缩放、异常回调及停止 OK")


def main():
    for fn in (t_pages, t_calibration_warnings, t_recalibrate_one_page, t_legacy, t_sheet,
               t_crosspage, t_switch_exec, t_mouse_packets, t_progress):
        fn()
    print("guitar_auto 页面/模式测试通过（和弦页 / 品格页 / 旧坐标迁移 / 跨页翻页 / 翻页执行）")


if __name__ == "__main__":
    main()
