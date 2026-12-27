# -*- coding: utf-8 -*-
"""《异环》钢琴自动弹奏界面。运行 python gui.py 或双击「启动界面.bat」。"""

import argparse
import os
import queue
import sys
import threading
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import piano_auto as pa  # noqa: E402
import gui_common as ui  # noqa: E402

SCORES = pa.resource_dir("piano", "scores")
HERE = os.path.dirname(SCORES)
SAMPLE = os.path.join("scores", "twinkle.txt")


def score_files():
    if not os.path.isdir(SCORES):
        return []
    names = sorted(n for n in os.listdir(SCORES) if n.lower().endswith((".txt", ".mid", ".midi")))
    return [os.path.join("scores", n) for n in names]


class App:
    def __init__(self, root: tk.Tk, recent_path=None):
        self.root = root
        ui.enable_tk_scaling(root)
        self.recent_path = recent_path or os.path.join(pa.default_state_dir(), "piano_recent.json")
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.diagnose_stop = threading.Event()
        self.diagnosing = False
        self.playing = False
        self.closing = False

        self.path = tk.StringVar()
        self.base = tk.IntVar(value=48)
        self.speed = tk.DoubleVar(value=1.0)
        self.hold = tk.DoubleVar(value=0.08)
        self.countdown = tk.IntVar(value=3)
        self.window_title = tk.StringVar(value="")
        self.sustain = tk.BooleanVar(value=False)
        self.humanize = tk.DoubleVar(value=0.0)
        self.post = tk.BooleanVar(value=False)
        self.auto_base = tk.BooleanVar(value=True)
        self.melody = tk.BooleanVar(value=False)

        root.title("钢琴自动弹奏 · NTE")

        pad = {"padx": 8, "pady": 6}
        frm = ttk.Frame(root)
        frm.pack(fill="both", expand=True, padx=10, pady=8)

        # 第一行：曲目
        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="曲谱文件").pack(side="left")
        self.combo = ttk.Combobox(row, textvariable=self.path, width=38,
                                  postcommand=self.refresh_scores)
        self.combo.pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="浏览…", command=self.browse).pack(side="left")
        self.refresh_scores()

        # 第二行：参数
        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="低音 1").pack(side="left")
        ttk.Spinbox(row, from_=36, to=72, textvariable=self.base, width=5).pack(side="left", padx=(2, 10))
        ttk.Label(row, text="MIDI 音高（48 = C3）").pack(side="left", padx=(0, 10))

        ttk.Label(row, text="速度").pack(side="left")
        ttk.Spinbox(row, from_=0.25, to=4.0, increment=0.05, textvariable=self.speed, width=6).pack(side="left", padx=(2, 10))

        ttk.Label(row, text="按键时长").pack(side="left")
        ttk.Spinbox(row, from_=pa.MIN_HOLD, to=4.0, increment=0.01, textvariable=self.hold,
                    width=6).pack(side="left", padx=(2, 10))

        ttk.Label(row, text="倒计时").pack(side="left")
        ttk.Spinbox(row, from_=0, to=30, textvariable=self.countdown, width=5).pack(side="left")

        # 窗口标题和选项分行显示，窄窗口下仍可编辑长标题。
        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="前台窗口含（实弹必填）").pack(side="left")
        self.window_combo = ttk.Combobox(row, textvariable=self.window_title, width=24)
        self.window_combo.pack(side="left", fill="x", expand=True, padx=6)
        self.scan_btn = ttk.Button(row, text="扫描窗口", command=self.scan_windows)
        self.scan_btn.pack(side="left")

        self.privileges = ui.PrivilegeBar(frm, "piano", self.log, self.on_close)
        self.privileges.row.pack(fill="x", padx=8, pady=3)

        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        ttk.Checkbutton(row, text="长音按实际时长", variable=self.sustain).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(row, text="兼容模式(PostMessage)", variable=self.post).pack(side="left")
        ttk.Checkbutton(row, text="MIDI 自动选音域", variable=self.auto_base).pack(side="left", padx=8)
        ttk.Checkbutton(row, text="只弹旋律(伴奏太厚时)", variable=self.melody).pack(side="left")

        # 操作按钮
        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        self.preview_btn = ttk.Button(row, text="试听（不按键）", command=self.preview)
        self.preview_btn.pack(side="left", padx=(0, 6))
        self.start_btn = ttk.Button(row, text="▶ 开始弹奏", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(row, text="■ 停止 (F12)", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        ttk.Button(row, text="键位表", command=self.show_mapping).pack(side="left")
        self.diagnose_btn = ttk.Button(row, text="诊断窗口", command=self.diagnose)
        self.diagnose_btn.pack(side="left", padx=6)

        # 日志
        self.logbox = tk.Text(frm, height=14, wrap="word", state="disabled")
        sb = ttk.Scrollbar(frm, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        self.logbox.pack(side="left", fill="both", expand=True, pady=(10, 0))
        sb.pack(side="left", fill="y", pady=(10, 0))

        self.status = tk.StringVar(value="点「试听（不按键）」查看静音时间轴。实弹前请先扫描并选择游戏窗口。")
        self.progress, self.time_label = ui.progress_row(root, frm, self.status)
        ui.fit_controls(root, self.logbox, 680, 500)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Destroy>", self._on_destroy, add="+")
        self._poll_id = root.after(80, self._poll)

    # ---------- 小工具 ----------
    def log(self, msg: str):
        if not self.closing:
            self.q.put(("log", str(msg)))

    def set_status(self, msg: str):
        self.q.put(("status", msg))

    def _poll(self):
        self._poll_id = None
        self._drain_log()
        if not self.closing or self.playing:
            self._poll_id = self.root.after(80, self._poll)

    def _drain_log(self):
        """只有主线程读写 Tk。关窗时等播放线程释放按键，再销毁窗口。"""
        while True:
            try:
                kind, value = self.q.get_nowait()
            except queue.Empty:
                return
            if kind == "done":
                self._done(value)
                if self.closing:
                    return
            elif self.closing:
                continue
            elif kind == "progress":
                self._set_progress(*value)
            elif kind == "status" and self.playing:
                self.status.set(value)
            elif kind == "diagnosed":
                self.diagnosing = False
                self.diagnose_btn.configure(state="normal")
            elif kind == "rewind":
                self.logbox.yview_moveto(0)
            elif kind == "log":
                self.logbox.configure(state="normal")
                self.logbox.insert("end", value + "\n")
                self.logbox.see("end")
                self.logbox.configure(state="disabled")

    def refresh_scores(self):
        recent = pa.load_recent_scores(self.recent_path)
        items = ui.score_choices(HERE, recent, score_files())
        self.combo.configure(values=items)
        if not self.path.get().strip():
            self.path.set(ui.initial_score(HERE, items, SAMPLE))

    def _remember(self, path):
        try:
            pa.record_recent_score(self.recent_path, path)
        except (OSError, ValueError) as exc:
            self.log(f"无法保存最近曲谱：{exc}")
        else:
            self.refresh_scores()

    def scan_windows(self):
        titles = pa.list_visible_windows()
        self.window_combo.configure(values=titles)
        self.log(f"扫描窗口：找到 {len(titles)} 个可见窗口标题。")

    def _set_progress(self, elapsed, total):
        ui.set_progress(self.progress, self.time_label, elapsed, total)

    def _on_progress(self, elapsed, total):
        if not self.closing:
            self.q.put(("progress", (elapsed, total)))

    def pick(self) -> Optional[str]:
        p = self.path.get().strip()
        if not p:
            messagebox.showinfo("提示", "请选择 .mid、.midi 或 .txt 曲谱文件。")
            return None
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            p = os.path.join(HERE, p)
        if not os.path.isfile(p):
            messagebox.showerror("找不到文件", p)
            return None
        return p

    def load(self):
        p = self.pick()
        if not p:
            return None
        try:
            if p.lower().endswith((".mid", ".midi")):
                timeline, base = pa.read_midi(p), self.base.get()
            else:
                timeline, base = pa.read_score(p, self.base.get())
        except Exception as e:
            messagebox.showerror("读取谱子失败", str(e))
            return None
        if not timeline:
            messagebox.showinfo("提示", "谱子里没有音符。")
            return None
        return p, timeline, base

    def _effective_base(self, p, timeline, base):
        """勾了「MIDI 自动选音域」时，在几个八度里挑折叠最少的 base"""
        if self.auto_base.get() and p.lower().endswith((".mid", ".midi")):
            nb = pa.best_base(timeline, base)
            if nb != base:
                self.log(f"自动选音域：低音 1 = {pa.midi_name(nb)}（{nb}）")
            return nb
        return base

    def _prepare(self, p, timeline, base):
        """统一处理：自动选音域 + 只弹旋律"""
        base = self._effective_base(p, timeline, base)
        if self.melody.get():
            before = len(timeline)
            timeline = pa.thin_chords(timeline, 1)
            if len(timeline) != before:
                self.log(f"只弹旋律：{before} → {len(timeline)} 个音符")
        return timeline, base

    # ---------- 按钮 ----------
    def browse(self):
        p = filedialog.askopenfilename(
            title="选择 MIDI 或简谱",
            initialdir=SCORES,
            filetypes=[("曲谱", "*.mid *.midi *.txt"), ("所有文件", "*.*")],
        )
        if p:
            self.path.set(p)
            self._remember(p)

    def preview(self, seconds=None):
        got = self.load()
        if not got:
            return
        p, timeline, base = got
        timeline, base = self._prepare(p, timeline, base)
        if not self.playing:
            try:
                speed = pa.checked_number(self.speed.get(), "速度")
                actions = pa.build_actions(timeline, base, self.hold.get(), self.sustain.get())
                self._set_progress(0.0, pa.checked_number(actions[-1][0] / speed, "演奏时长"))
            except (tk.TclError, ValueError, OverflowError) as exc:
                self._set_progress(0.0, 0.0)
                messagebox.showerror("参数无效", f"请检查速度与按键时长。\n{exc}")
                return
        self._remember(p)
        folded = sum(1 for _t, _d, m in timeline if pa.fit_range(m, base) != m)
        total = max(t + d for t, d, m in timeline)
        limit = 25 if seconds is None else sum(t < seconds for t, _d, _m in timeline)
        self.log(f"—— 试听：{os.path.basename(p)} ——")
        self.log(f"音符 {len(timeline)} 个，时长 {total:.1f}s，base={base}"
                 + (f"，{folded} 个音超出音域，已按八度折叠" if folded else ""))
        pa.show(timeline, base, limit=limit, write=self.log)
        if not self.playing:
            scope = f"前 {seconds} 秒" if seconds is not None else "开头"
            self.status.set(f"已显示{scope}的时间轴。全曲 {len(timeline)} 个音符，静音试听未发送按键。")
            if seconds is not None:
                self.q.put(("rewind", None))  # 新手首次打开时从时间零点开始看

    def show_mapping(self):
        try:
            base = self.base.get()
        except tk.TclError:
            messagebox.showerror("参数无效", "低音 1 应为整数 MIDI 音高。")
            return
        if self.path.get().strip():
            got = self.load()
            if not got:
                return
            base = self._effective_base(*got)
        self.log("—— 键位表 ——")
        pa.print_mapping(base, write=self.log)

    def diagnose(self):
        """8 秒内打印前台窗口的标题/进程/管理员状态，方便填窗口标题"""
        if self.closing or self.diagnosing:
            return
        self.diagnosing = True
        self.diagnose_btn.configure(state="disabled")
        self.log("—— 诊断：8 秒内切到游戏窗口 ——")

        def work():
            try:
                pa.probe(8, write=self.log, stop_evt=self.diagnose_stop)
            except Exception as exc:
                self.log(f"诊断失败：{exc}")
            finally:
                self.q.put(("diagnosed", None))

        self.diagnose_thread = threading.Thread(target=work, daemon=True)
        self.diagnose_thread.start()

    def start(self):
        if self.playing or self.closing:
            return
        window = self.window_title.get().strip()
        if not window:
            messagebox.showwarning("请选择目标窗口", "实弹前请点「扫描窗口」选择游戏窗口，或输入游戏窗口标题。\n"
                                   "只看时间轴可直接点「试听（不按键）」。")
            return
        got = self.load()
        if not got:
            return
        p, timeline, base = got
        timeline, base = self._prepare(p, timeline, base)
        # Tk 变量在主线程一次性读取，当前一轮的速度和总时长保持一致。
        try:
            args = argparse.Namespace(
                window=window, ignore_focus=False,
                post=self.post.get(), no_scancode=False, countdown=self.countdown.get(),
                speed=self.speed.get(), humanize=self.humanize.get())
            hold = self.hold.get()
            pa.checked_number(args.speed, "速度")
            pa.checked_number(args.countdown, "倒计时", allow_zero=True)
            pa.checked_number(args.humanize, "随机抖动", allow_zero=True)
            actions = pa.build_actions(timeline, base, hold, self.sustain.get())
            total = pa.checked_number(actions[-1][0] / args.speed, "演奏时长")
        except (tk.TclError, ValueError, OverflowError) as exc:
            messagebox.showerror("参数无效", f"请检查速度、按键时长和倒计时。\n{exc}")
            return
        self._remember(p)
        self._set_progress(0.0, total)
        folded = sum(1 for _t, _d, m in timeline if pa.fit_range(m, base) != m)
        self.log(f"—— 开始：{os.path.basename(p)}，{len(timeline)} 个音符"
                 + (f"（{folded} 个折叠）" if folded else "") + " ——")

        self.stop_evt = threading.Event()
        self.playing = True
        self.privileges.set_busy(True)
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.thread = threading.Thread(target=self._run, args=(actions, args), daemon=True)
        self.thread.start()

    def _run(self, actions, args):
        sender = None
        result = "已停止。"
        try:
            pa.start_panic(self.stop_evt)
            for i in range(args.countdown, 0, -1):
                if self.stop_evt.is_set():
                    return
                self.set_status(f"{i} 秒后开始，请切到游戏窗口…")
                self.log(f"{i} …")
                if self.stop_evt.wait(1):
                    return
            if self.stop_evt.is_set():
                return

            target = ui.check_playback_window(args.window)
            ui.check_privilege(target, self.privileges.elevated, self.log)
            guard = ui.foreground_guard(args.window, target)

            # 兼容模式也只发给刚核验的前台窗口，避免另一个同名窗口收到输入。
            sender = pa._make_sender(args, hwnd=target)
            self.set_status("弹奏中… F12 可停止")
            pa.play(actions, args.speed, args.humanize, self.stop_evt, sender,
                    guard=guard, loop=False, on_progress=self._on_progress)
            if not self.stop_evt.is_set():
                result = None
        except RuntimeError as exc:
            self.log(str(exc))
            result = exc
        except Exception:
            self.log("弹奏失败：\n" + traceback.format_exc())
            result = "弹奏失败，请检查日志。"
        finally:
            self.stop_evt.set()  # 结束本轮的 F12 监听
            try:
                if sender:
                    sender.release_all()
            except Exception as exc:
                result = f"松键失败，请检查按键状态：{exc}"
                self.log(result)
            self.q.put(("done", result))

    def _done(self, result=None):
        self.playing = False
        if self.closing:
            self.root.destroy()
            return
        self.privileges.set_busy(False)
        self.status.set(str(result) if result else "弹奏结束。")
        if result is not None:
            self._set_progress(0.0, 0.0)
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        if isinstance(result, ui.ElevationRequired):
            self.privileges.prompt()

    def stop(self):
        if not self.playing or self.closing or self.stop_evt.is_set():
            return
        self.stop_evt.set()
        self.set_status("正在停止…")
        self.log("[停止] 已请求停止")

    def on_close(self):
        if self.closing:
            return
        self.closing = True
        self.diagnose_stop.set()
        self.stop_evt.set()
        if not self.playing:
            self.root.destroy()

    def _on_destroy(self, event):
        # 测试窗口或宿主也可能直接 destroy，不经过 WM_DELETE_WINDOW。
        if event.widget is self.root:
            self.closing = True
            self.diagnose_stop.set()
            self.stop_evt.set()
            if self._poll_id is not None:
                self.root.after_cancel(self._poll_id)
                self._poll_id = None


def main(quick_preview=False):
    root = tk.Tk()
    app = App(root)
    if quick_preview:
        # 内置文件缺失时直接提示，不能悄悄打开历史里的私人曲谱。
        app.path.set(SAMPLE)
        root.after(0, app.preview, 10)
    root.mainloop()
    return 0


if __name__ == "__main__":
    pa.cli_common.configure_utf8()
    sys.exit(main())
