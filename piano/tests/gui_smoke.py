# -*- coding: utf-8 -*-
"""隐藏 Tk 窗口测试。隔离最近记录，用假发送器验证完整播放和停止流程。"""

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
import piano_auto as pa


def run_player(root, app, stop=False):
    """让主线程轮询队列并处理播放收尾。"""
    errors = []
    root.report_callback_exception = lambda _cls, exc, _tb: errors.append(exc)

    def start():
        app.start()
        if stop:
            app.stop()
        poll()

    def poll():
        if app.playing:
            root.after(10, poll)
        else:
            root.quit()

    timeout = root.after(4000, root.quit)
    root.after(0, start)
    root.mainloop()
    root.after_cancel(timeout)
    assert not errors, errors
    assert not app.playing, "播放线程未按时结束"
    assert not app.start_btn.instate(["disabled"]) and app.stop_btn.instate(["disabled"])


def exercise(root, tmp):
    store = str(tmp / "piano_recent.json")
    missing = str(tmp / "missing.txt")
    song = tmp / "简谱 (测试).txt"
    song.write_text("tempo 120\nC4:1\n", encoding="utf-8")
    pa.record_recent_score(store, missing)
    with mock.patch.object(pa, "default_state_dir", side_effect=AssertionError("测试不应使用真实目录")):
        app = gui.App(root, recent_path=store)
    root.update()

    def log_text():
        app._drain_log()
        return app.logbox.get("1.0", "end")

    assert missing not in app.combo["values"]
    assert Path(app.path.get()).name == "twinkle.txt"
    assert not app.window_title.get()
    with mock.patch.object(gui.messagebox, "showwarning") as warn, \
            mock.patch.object(gui.threading, "Thread") as worker:
        for blank, post in (("", False), ("  \t", True)):
            app.window_title.set(blank)
            app.post.set(post)
            app.start_btn.invoke()
            assert not app.playing and "扫描窗口" in warn.call_args.args[1]
        assert warn.call_count == 2
        worker.assert_not_called()
    app.post.set(False)
    assert pa.load_recent_scores(store) == [missing], "未开始演奏时不应修改历史"
    print("启动示例、空白实弹目标拦截 OK")
    assert isinstance(app.window_combo, ttk.Combobox)
    assert not app.window_combo.instate(["readonly"])
    app.window_title.set("自定义标题")
    with mock.patch.object(pa, "list_visible_windows", return_value=["异环", "测试窗口"]) as scan:
        app.scan_btn.invoke()
        root.update()
        scan.assert_called_once_with()
    assert tuple(app.window_combo["values"]) == ("异环", "测试窗口")
    assert app.window_title.get() == "自定义标题"
    assert "找到 2 个" in log_text()
    with mock.patch.object(pa, "list_visible_windows", return_value=[]):
        app.scan_windows()
        root.update()
    assert not app.window_combo["values"] and "找到 0 个" in log_text()
    print("扫描窗口、可编辑标题 OK")

    assert isinstance(app.progress, ttk.Progressbar)
    assert str(app.progress["mode"]) == "determinate" and float(app.progress["maximum"]) == 100
    assert isinstance(app.time_label, ttk.Label) and app.time_label["text"] == "00:00 / 00:00"
    with mock.patch.object(root, "after", side_effect=AssertionError("后台线程不能操作 Tk")) as after:
        worker = threading.Thread(target=app._on_progress, args=(61, 122))
        worker.start()
        worker.join(2)
        assert not worker.is_alive() and not app.q.empty()
        after.assert_not_called()
    assert float(app.progress["value"]) == 0
    app._drain_log()
    assert float(app.progress["value"]) == 50 and app.time_label["text"] == "01:01 / 02:02"
    app._on_progress(99, 5)
    app._drain_log()
    assert float(app.progress["value"]) == 100 and app.time_label["text"] == "00:05 / 00:05"
    print("进度队列与主线程刷新 OK")

    with mock.patch.object(gui.filedialog, "askopenfilename", return_value=str(song)):
        app.browse()
    assert app.path.get() == str(song) and app.combo["values"][0] == str(song)
    assert pa.load_recent_scores(store)[0] == str(song)
    app.refresh_scores()
    assert app.path.get() == str(song)
    app.path.set("scores/twinkle.txt")
    app.preview_btn.invoke()
    root.update()
    assert "音符" in log_text() and "→ A" in log_text(), log_text()
    items = app.combo["values"]
    assert any(p.endswith("birthday.txt") for p in items)
    assert sum(p.endswith("twinkle.txt") for p in items) == 1 and items[0].endswith("twinkle.txt")
    assert str(song) in items and missing not in items
    assert float(app.progress["value"]) == 0 and app.time_label["text"] != "00:00 / 00:00"

    app.show_mapping()
    root.update()
    assert "低音" in log_text() and "Ctrl+E" in log_text(), log_text()
    with mock.patch.object(pa, "print_mapping") as mapping:
        with mock.patch.object(pa, "read_score", return_value=([(0, 1, 62)], 62)):
            app.show_mapping()
            mapping.assert_called_once_with(62, write=app.log)
        app.path.set("tests/basic.mid")
        with mock.patch.object(pa, "read_midi", return_value=[(0, 1, 99)]):
            app.show_mapping()
            mapping.assert_called_with(72, write=app.log)
            app.auto_base.set(False)
            app.show_mapping()
            mapping.assert_called_with(48, write=app.log)
            app.auto_base.set(True)
    app.path.set("tests/basic.mid")
    app.preview()
    root.update()
    assert "八度折叠" in log_text() and pa.load_recent_scores(store)[0].endswith("basic.mid")
    print("最近曲谱、简谱与 MIDI 试听、键位表 OK")

    app.path.set(missing)
    assert app.load() is None
    assert pa.load_recent_scores(store)[0].endswith("basic.mid")
    app.path.set(str(song))
    app.countdown.set(0)
    app.window_title.set("异环")
    sender = mock.Mock()
    with mock.patch.object(pa, "start_panic"), mock.patch.object(pa, "foreground_hwnd", return_value=1), \
            mock.patch.object(gui.ui, "window_elevation", return_value=False), \
            mock.patch.object(pa, "window_pid", return_value=os.getpid() + 1) as pid, \
            mock.patch.object(pa, "_win_title", return_value="异环"), \
            mock.patch.object(pa, "_make_sender", return_value=sender) as make:
        run_player(root, app)
        assert pa.load_recent_scores(store)[0] == str(song)
        assert app.status.get() == "弹奏结束。" and float(app.progress["value"]) == 100
        sender.key_down.assert_called_once()
        sender.key_up.assert_called_once()
        sender.release_all.assert_called_once()
        app.countdown.set(3)
        run_player(root, app, stop=True)
        assert float(app.progress["value"]) == 0 and app.time_label["text"] == "00:00 / 00:00"
        assert "已停止" in app.status.get()
        app.countdown.set(0)
        app.window_title.set("不存在的标题")
        run_player(root, app)
        assert "不匹配" in app.status.get()
        pid.return_value = os.getpid()
        app.window_title.set("异环")
        run_player(root, app)
        assert "游戏切到前台" in app.status.get()
        make.assert_called_once_with(mock.ANY, hwnd=1)
        pid.return_value = os.getpid() + 1
        app.post.set(True)
        with mock.patch.object(pa, "foreground_hwnd", side_effect=[11, 12]):
            run_player(root, app)
        assert "已切换" in app.status.get()
        assert make.call_args.kwargs["hwnd"] == 11
        sender.key_down.assert_called_once()
    print("假发送器播放、倒计时停止、前台保护和按钮复位 OK")
    app.hold.set(0.049)
    with mock.patch.object(gui.threading, "Thread") as worker:
        app.start()
        worker.assert_not_called()
        assert "0.05" in gui.messagebox.showerror.call_args.args[1]
    app.hold.set(0.05)
    app.preview()
    assert "音符" in log_text()
    with mock.patch.object(pa, "start_panic"), mock.patch.object(pa, "play"), \
            mock.patch.object(gui.ui, "check_playback_window", return_value=123), \
            mock.patch.object(gui.ui, "window_elevation", return_value=False), \
            mock.patch.object(pa, "_make_sender") as make:
        for failure in (None, OSError("模拟松键异常")):
            make.return_value.release_all.side_effect = failure
            app.start()
            app.thread.join(2)
            assert not app.thread.is_alive() and app.playing
            app.stop()  # 后台已收尾，主线程尚未处理完成通知。
            app._drain_log()
            assert not app.playing and not app.start_btn.instate(["disabled"])
            assert ("松键失败" if failure else "弹奏结束") in app.status.get()
    with mock.patch.object(pa, "probe", side_effect=OSError("模拟诊断失败")):
        app.diagnose()
        app.diagnose_thread.join(2)
        assert not app.diagnose_thread.is_alive()
        assert "模拟诊断失败" in log_text()
        assert not app.diagnosing and not app.diagnose_btn.instate(["disabled"])
    return app


def close_during_diagnosis(root, app):
    started = threading.Event()
    cancelled = threading.Event()

    def probe(seconds, *, write, stop_evt):
        write("模拟前台信息")
        started.set()
        if stop_evt.wait(3):
            cancelled.set()
        write("关窗后到达的消息")

    output = sys.stdout
    with mock.patch.object(pa, "probe", side_effect=probe) as run, \
            mock.patch.object(root, "after", side_effect=AssertionError("后台线程不能操作 Tk")) as after:
        app.diagnose_btn.invoke()
        assert started.wait(2)
        assert sys.stdout is output and app.diagnose_btn.instate(["disabled"])
        app.diagnose()
        run.assert_called_once()
        app.show_mapping()
        app.preview()
        app._drain_log()
        assert "模拟前台信息" in app.logbox.get("1.0", "end")
        app.on_close()
        app.diagnose_thread.join(2)
        assert cancelled.is_set() and not app.diagnose_thread.is_alive()
        assert sys.stdout is output
        after.assert_not_called()
    print("诊断异常复位、防重入、并发试听及关窗取消 OK")


def close_during_playback(tmp):
    root = tk.Tk()
    root.withdraw()
    app = gui.App(root, recent_path=str(tmp / "close_recent.json"))
    app.window_title.set("游戏")
    app.countdown.set(0)
    started = threading.Event()
    order = []

    def playing(actions, speed, humanize, stop, sender, **kwargs):
        started.set()
        stop.wait(3)

    def destroyed(event):
        if event.widget is root:
            order.append(("destroy", threading.current_thread()))

    root.bind("<Destroy>", destroyed, add="+")
    with mock.patch.object(pa, "start_panic"), mock.patch.object(pa, "play", side_effect=playing), \
            mock.patch.object(gui.ui, "check_playback_window", return_value=321), \
            mock.patch.object(gui.ui, "window_elevation", return_value=False), \
            mock.patch.object(pa, "_make_sender") as make, \
            mock.patch.object(root, "after", side_effect=AssertionError("播放线程不能操作 Tk")) as after:
        make.return_value.release_all.side_effect = lambda: order.append(("release", threading.current_thread()))
        app.start()
        assert started.wait(2)
        app.on_close()
        assert app.playing and root.winfo_exists()
        app.thread.join(2)
        assert not app.thread.is_alive()
        app._drain_log()
        after.assert_not_called()
        assert order == [("release", app.thread), ("destroy", threading.main_thread())], order
    print("播放中关窗先松键，再由主线程销毁窗口 OK")


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory(dir=HERE) as tmp, \
                mock.patch.object(gui.messagebox, "showinfo"), mock.patch.object(gui.messagebox, "showerror"):
            app = exercise(root, Path(tmp))
            close_during_diagnosis(root, app)
            root = None
            close_during_playback(Path(tmp))
    finally:
        if root:
            root.destroy()
    print("GUI smoke OK")


if __name__ == "__main__":
    main()
