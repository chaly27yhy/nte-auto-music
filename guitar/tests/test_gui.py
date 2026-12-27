# -*- coding: utf-8 -*-
"""在隐藏窗口验证玩法切换、进度队列、历史、导出和播放收尾。"""

import os
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import gui

ga, pa = gui.ga, gui.pa
MIDI = os.path.join(HERE, "chord_prog.mid")
PIANO = os.path.join(os.path.dirname(ROOT), "piano", "scores", "twinkle.txt")
CHORD = os.path.join(ROOT, "songs", "example.txt")
FRET = os.path.join(ROOT, "songs", "fret_example.txt")


def calibration():
    # 一页合成坐标即可覆盖跨页映射，测试不依赖用户的校准或真实显示器。
    return {"pages": {"1": {"pos": [[i, i + 1] for i in range(6)]}}}


def log_text(app):
    app._drain_log()
    return app.logbox.get("1.0", "end")


def select_mode(app, mode):
    app.mode.set(mode)
    app.on_mode_change()


def check_window_progress(root, app):
    assert isinstance(app.window_combo, ttk.Combobox) and not app.window_combo.instate(["readonly"])
    app.window_title.set("自定义标题")
    with mock.patch.object(pa, "list_visible_windows", return_value=["异环", "其他窗口"]) as scan:
        app.scan_btn.invoke()
        scan.assert_called_once_with()
    assert tuple(app.window_combo["values"]) == ("异环", "其他窗口")
    assert app.window_title.get() == "自定义标题" and "找到 2 个" in log_text(app)
    with mock.patch.object(pa, "list_visible_windows", return_value=[]):
        app.scan_windows()
    assert not app.window_combo["values"] and "找到 0 个" in log_text(app)
    assert isinstance(app.progress, ttk.Progressbar)
    assert str(app.progress["mode"]) == "determinate" and float(app.progress["maximum"]) == 100
    assert isinstance(app.time_label, ttk.Label) and app.time_label["text"] == "00:00 / 00:00"

    thread = threading.Thread(target=app._on_progress, args=(31.0, 124.0))
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive() and not app.q.empty()
    assert float(app.progress["value"]) == 0, "工作线程不能直接操作控件"
    root.after(160, root.quit)
    root.mainloop()
    assert float(app.progress["value"]) == 25 and app.time_label["text"] == "00:31 / 02:04"
    app.q.put(("progress", 99, 0))
    app._drain_log()
    assert float(app.progress["value"]) == 0 and app.time_label["text"] == "00:00 / 00:00"
    print("窗口扫描、编辑标题、工作线程进度队列和主线程刷新 OK")


def check_songs(app, tmp, store):
    assert app.path.get() == PIANO
    select_mode(app, "chord")
    assert app.path.get() == CHORD
    select_mode(app, "fret")
    assert app.path.get() == FRET
    select_mode(app, "keys")
    assert app.path.get() == PIANO
    for path in (PIANO, MIDI):
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value=path):
            app.browse()
        assert app.combo["values"][0] == path and pa.load_recent_scores(store)[0] == path
    app.path.set(PIANO)
    app.preview()
    text = log_text(app)
    assert "时间轴" in text and "→" in text and ("Q" in text or "L" in text), text[:800]
    assert app.combo["values"].count(PIANO) == 1 and app.combo["values"][0] == PIANO
    assert app.time_label["text"] != "00:00 / 00:00"

    select_mode(app, "chord")
    assert MIDI in app.combo["values"] and CHORD in app.combo["values"]
    assert PIANO not in app.combo["values"] and FRET not in app.combo["values"]
    app.path.set(CHORD)
    app.preview_btn.invoke()
    assert "下扫" in log_text(app)
    assert "已校准 0/6" in log_text(app) and "还没校准" in log_text(app)
    assert app.combo["values"].count(CHORD) == 1 and pa.load_recent_scores(store)[0] == CHORD

    custom = tmp / "品格谱.TXT"
    custom.write_text("mode fret\npage 1\nI:4\n", encoding="utf-8")
    pa.record_recent_score(store, str(custom))
    pa.record_recent_score(store, str(tmp / "missing.txt"))
    app.path.set(MIDI)
    select_mode(app, "fret")
    items = app.combo["values"]
    assert items[0] == str(custom) and FRET in items and CHORD not in items
    assert app.path.get() == str(custom) and all(p.lower().endswith(".txt") for p in items)
    assert all(os.path.isfile(p) for p in items)
    before = pa.load_recent_scores(store)
    for invalid in (MIDI, PIANO, CHORD):
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value=invalid):
            app.browse()
        assert app.path.get() == str(custom) and pa.load_recent_scores(store) == before
        assert "品格" in gui.messagebox.showinfo.call_args.args[1]
    custom.unlink()
    app.refresh_songs()
    assert app.path.get() == FRET and str(custom) not in app.combo["values"]
    app.preview()
    assert "下扫" in log_text(app) and pa.load_recent_scores(store)[0] == FRET
    app.show_mapping()
    assert "第 1 页" in log_text(app)
    app.diagnose()
    assert "前台窗口" in log_text(app)
    app.page.set(5)
    select_mode(app, "chord")
    assert app.page.get() == 1 and MIDI in app.combo["values"]
    shared = tmp / "C5.txt"
    shared.write_text("C5:4\n", encoding="utf-8")
    assert gui.matches_mode(str(shared), "keys") and gui.matches_mode(str(shared), "chord")
    assert not gui.matches_mode(str(shared), "fret")
    print("三种玩法试听、历史合并、品格过滤、页码、键位表和诊断 OK")


def check_preview_boundaries(app, tmp, store):
    select_mode(app, "chord")
    sheet = ga.read_sheet(FRET)
    app.path.set(FRET)
    recent = pa.load_recent_scores(store)
    with mock.patch.object(app, "_load_wheel_sheet", return_value=sheet), \
            mock.patch.object(ga, "build_events", side_effect=AssertionError) as build:
        app.preview()
        assert "模式不一致" in log_text(app) and sheet.mode == "fret"
        build.assert_not_called()
        assert pa.load_recent_scores(store) == recent
    select_mode(app, "keys")
    app.path.set(PIANO)
    app.speed.set(1e-308)
    with mock.patch.object(gui.ui, "set_progress") as progress:
        app.preview()
        assert "演奏时长必须是" in log_text(app)
        progress.assert_not_called()
    app.speed.set(1)
    app.hold.set(0.049)
    with mock.patch.object(gui.threading, "Thread") as worker:
        app.start()
        assert "0.05" in gui.messagebox.showerror.call_args.args[1]
        worker.assert_not_called()
    app.hold.set(0.05)
    user_song = tmp / "键位 曲谱.txt"
    user_song.write_text("tempo 80\nC4:1", encoding="utf-8")
    pa.record_recent_score(store, str(user_song))
    pa.record_recent_score(store, PIANO)
    with mock.patch.dict(os.environ, USERPROFILE=str(tmp)):
        app.path.set("~/键位 曲谱.txt")
        app.refresh_songs()
        assert gui.song_path(app.path.get()) == str(user_song)
        app.preview()
        assert pa.load_recent_scores(store)[0] == str(user_song)
        assert user_song.name in app.status.get()
        app.countdown.set(0)
        with mock.patch.object(gui.threading, "Thread") as worker:
            app.start()
            assert worker.call_args.kwargs["args"][0]["path"] == str(user_song)
            app.stop()
            app._finish()
        select_mode(app, "chord")
        src = tmp / "原始 曲谱.mid"
        src.write_bytes(Path(MIDI).read_bytes())
        app.path.set("~/原始 曲谱.mid")
        with mock.patch.object(gui.filedialog, "asksaveasfilename", return_value="~/已导出.txt"):
            app.export_sheet()
        assert (tmp / "已导出.txt").read_text(encoding="utf-8") == ga.midi_to_sheet(src)[2]
    print("模式冲突、时长溢出、按键下限及用户目录路径 OK")


def check_export(app, tmp):
    output = tmp / "圆盘和弦谱.txt"
    with mock.patch.object(gui.filedialog, "asksaveasfilename", return_value=str(output)) as save:
        select_mode(app, "keys")
        app.path.set(MIDI)
        app.export_btn.invoke()
        assert "和弦圆盘" in gui.messagebox.showinfo.call_args.args[1]
        select_mode(app, "chord")
        app.path.set(CHORD)
        app.export_btn.invoke()
        assert ".mid" in gui.messagebox.showinfo.call_args.args[1]
        save.assert_not_called()

        app.path.set(MIDI)
        save.return_value = ""
        app.export_btn.invoke()
        assert not output.exists()
        save.return_value = str(output)
        app.export_btn.invoke()
        assert save.call_args.kwargs["defaultextension"] == ".txt"
        assert output.read_text(encoding="utf-8") == ga.midi_to_sheet(MIDI)[2]
        assert ga.read_sheet(output).blocks[-1] == ("F/A", 4, "4")
        assert "已导出和弦谱" in log_text(app)

        bad = tmp / "invalid.mid"
        bad.write_bytes(b"bad-midi")
        app.path.set(str(bad))
        before = output.read_bytes()
        app.export_btn.invoke()
        assert gui.messagebox.showerror.call_args.args[0] == "导出失败"
        assert output.read_bytes() == before
    print("导出按钮、模式与格式提示、取消、错误处理和文件回读 OK")


def check_calibration(app):
    select_mode(app, "chord")
    app.path.set(CHORD)
    app.page.set(2)
    data = calibration()
    with mock.patch.object(ga, "load_chords", return_value=data), \
            mock.patch.object(ga, "screen_size", return_value=[1920, 1080]), \
            mock.patch.object(gui, "messagebox") as messages, \
            mock.patch.object(gui.threading, "Thread") as worker:
        app.preview_btn.invoke()
        summary = "当前第 2 页已校准 0/6 个扇区，跨页可用名称共 24 个"
        assert summary in log_text(app)
        app.diagnose()
        assert log_text(app).count(summary) == 2
        app.page.set(1)
        app.diagnose()
        assert "当前第 1 页已校准 6/6 个扇区" in log_text(app)
        data["screen"] = [1280, 720]
        data["pages"]["1"]["pos"][1] = [0, 1]
        app.preview_btn.invoke()
        assert not messages.mock_calls, "试听不应要求校准或确认"
        messages.askyesno.return_value = False
        app.start_btn.invoke()
        messages.askyesno.assert_called_once()
        detail = messages.askyesno.call_args.args[1]
        assert "1920×1080" in detail and "1280×720" in detail and "坐标重复" in detail
        assert messages.askyesno.call_args.kwargs["default"] == "no"
        assert not app.playing
        worker.assert_not_called()

        messages.askyesno.return_value = True
        cfg = app._config(CHORD, "chord", ga.read_sheet(CHORD))
        assert app._check_calibration(cfg)
        assert cfg["coords"]["G"] == [0, 1]

        data["pages"].clear()
        app.start_btn.invoke()
        assert "2 点快速校准" in messages.showwarning.call_args.args[1]
        data["pages"]["1"] = {"pos": [[1, 2], None]}
        assert "已校准 1/6" in gui.calibration_summary(data, "1", "chord")
        app.start_btn.invoke()
        assert "缺少坐标" in messages.showwarning.call_args.args[0]
        worker.assert_not_called()
        assert not app.playing

    with mock.patch.object(ga, "load_chords", side_effect=ValueError("校准文件格式错误")), \
            mock.patch.object(gui, "messagebox") as messages:
        app.preview_btn.invoke()
        assert "仅试听无需校准" in log_text(app)
        app.start_btn.invoke()
        messages.showerror.assert_called_once()
        assert not app.playing
    print("本页校准计数、跨页复用、分辨率及重复坐标警告、取消和缺失校准保护 OK")


def check_player(app, store):
    def simulate(events, speed, stop_evt, *args, **kwargs):
        assert threading.current_thread() is not threading.main_thread()
        assert events and speed > 0 and not stop_evt.is_set()
        kwargs["on_progress"](0.0, 4.0)
        kwargs["on_progress"](4.0, 4.0)

    with mock.patch.object(pa, "start_panic"), mock.patch.object(gui.ui, "check_playback_window"), \
            mock.patch.object(gui.gk, "Sender") as keys, mock.patch.object(pa, "play") as play, \
            mock.patch.object(ga, "GuitarSender") as wheel, mock.patch.object(ga, "send_mouse"), \
            mock.patch.object(ga, "load_chords", return_value=calibration()) as load:
        def simulate_keys(events, speed, humanize, stop_evt, *args, **kwargs):
            simulate(events, speed, stop_evt, *args, **kwargs)

        play.side_effect = simulate_keys
        wheel.return_value.play_events.side_effect = simulate
        app.window_title.set("异环")
        app.countdown.set(0)
        for mode, path in (("keys", PIANO), ("chord", MIDI), ("fret", FRET)):
            select_mode(app, mode)
            app.path.set(path)
            app.start_btn.invoke()
            app.thread.join(3)
            assert not app.thread.is_alive(), "工作线程不应等待 Tk 主线程"
            assert app.playing and float(app.progress["value"]) == 0
            app._drain_log()
            assert not app.playing and app.status.get() == "演奏结束。", log_text(app)[-800:]
            assert float(app.progress["value"]) == 100 and app.time_label["text"] == "00:04 / 00:04"
            assert pa.load_recent_scores(store)[0] == path
            assert app.stop_btn.instate(["disabled"]) and not app.start_btn.instate(["disabled"])
        keys.return_value.release_all.assert_called_once()
        play.assert_called_once()
        assert wheel.return_value.play_events.call_count == 2
        assert load.call_count == 2, "每轮只校验和使用同一份坐标，钢琴键模式不读校准文件"

        app.countdown.set(5)
        app.start_btn.invoke()
        app.stop_btn.invoke()
        app.thread.join(2)
        assert not app.thread.is_alive()
        app._drain_log()
        assert "已停止" in app.status.get() and float(app.progress["value"]) == 0
        assert app.time_label["text"] == "00:00 / 00:00" and wheel.return_value.play_events.call_count == 2

        # MIDI 末尾在第 4 页，再次循环时首个动作应先翻回第 1 页。
        starts = []

        def two_rounds(events, speed, stop_evt, **kwargs):
            starts.append(events[0][1:])
            wheel.return_value.page = 4
            if len(starts) >= 2:
                stop_evt.set()

        wheel.return_value.play_events.side_effect = two_rounds
        select_mode(app, "chord")
        app.path.set(MIDI)
        app.countdown.set(0)
        app.loop.set(True)
        app.start_btn.invoke()
        app.thread.join(2)
        app._drain_log()
        assert starts == [("move", "C"), ("switch", "1")], starts
        assert not app.playing
        app.loop.set(False)
    print("三种玩法工作线程、最近曲谱写入、停止及完成进度 OK")


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory(dir=HERE) as tmp, mock.patch.object(gui, "messagebox"), \
                mock.patch.object(ga, "CHORDS_FILE", str(Path(tmp, "chords.json"))), \
                mock.patch.object(pa, "default_state_dir", side_effect=AssertionError("不应使用真实目录")):
            store = str(Path(tmp, "guitar_recent.json"))
            app = gui.App(root, recent_path=store)
            check_window_progress(root, app)
            check_songs(app, Path(tmp), store)
            check_export(app, Path(tmp))
            check_calibration(app)
            check_player(app, store)
            check_preview_boundaries(app, Path(tmp), store)
    finally:
        root.destroy()
    print("GUI smoke OK")


if __name__ == "__main__":
    main()
