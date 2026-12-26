# -*- coding: utf-8 -*-
"""《异环》吉他自动弹奏 —— 图形启动页

三种玩法都能在这里选：
  钢琴键模式   → guitar_keys.py 的 36 键键盘
  和弦圆盘      → guitar_auto.py 的和弦页（4 页 × 6）
  品格圆盘      → guitar_auto.py 的品格页（5 页 × 6）

运行：python gui.py   （或双击 启动吉他界面.bat）
"""

import contextlib
import ctypes
import io
import math
import os
import queue
import sys
import threading
import tkinter as tk
import traceback
from tkinter import ttk, filedialog, messagebox

if not getattr(sys, "frozen", False):
    module_dir = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, module_dir)
    sys.path.insert(0, os.path.join(os.path.dirname(module_dir), "piano"))

import guitar_auto as ga  # noqa: E402
import guitar_keys as gk  # noqa: E402
import piano_auto as pa  # noqa: E402
import gui_common as ui  # noqa: E402
from wheel_calibration import CalibrationPanel  # noqa: E402

SONGS = pa.resource_dir("guitar", "songs")
HERE = os.path.dirname(SONGS)
SAMPLES = {
    "keys": os.path.join(pa.resource_dir("piano", "scores"), "twinkle.txt"),
    "chord": os.path.join(SONGS, "example.txt"),
    "fret": os.path.join(SONGS, "fret_example.txt"),
}

MODES = (
    ("keys", "钢琴键模式"),
    ("chord", "和弦圆盘"),
    ("fret", "品格圆盘"),
)
MODE_LABEL = dict(MODES)
FRET_NAMES = {name for page in ga.FRET_PAGES.values() for name in page}


def _text_mode(path):
    """只读一小段谱头，识别同为 .txt 的三种曲谱。无法判断时保留供手动选择。"""
    try:
        with open(path, encoding="utf-8-sig") as src:
            header = src.read(4096)
    except (OSError, UnicodeError):
        return None
    wheel_header = ambiguous = False
    for line in header.splitlines():
        line = line.split(";", 1)[0].strip()
        if not line or line == "#" or line.startswith(("# ", "#\t")):
            continue
        words = line.replace("=", " ").replace("|", " ").split()
        if not words:
            continue
        key = words[0].lower()
        if key == "mode" and len(words) > 1:
            return "fret" if words[1].lower() in ("品格", "fret", "scale") else "chord"
        if key in ("pattern", "page"):
            # mode 可能在 page 之后，扫描到第一个明确的名称再决定。
            wheel_header = True
            continue
        if key in ("tempo", "bpm"):
            continue
        if key == "base":
            return "keys"
        for word in words:
            name = word.split(":", 1)[0]
            if name in FRET_NAMES:
                return "fret"
            if name in ga.CHORD_PAGE_OF:
                if wheel_header or not pa._NAME_RE.fullmatch(name):
                    return "chord"
                # C5、G7、C9 等既是音名也可能是和弦，继续寻找能确定模式的后续音符。
                ambiguous = True
                continue
            if name.lower() in ("-", "r", "rest"):
                return "keys"
            try:
                pa.token_to_midi(name, gk.BASE)
                return "keys"
            except ValueError:
                return None
    return "ambiguous" if ambiguous else None


def matches_mode(path, mode):
    if path.lower().endswith((".mid", ".midi")):
        return mode != "fret"
    if not path.lower().endswith(".txt"):
        return False
    found = _text_mode(path)
    return found in (None, mode) or (found == "ambiguous" and mode != "fret")


def songs_for(mode):
    """按玩法列出可选曲谱。"""
    out = []
    dirs = [SONGS]
    if mode == "keys":
        dirs.insert(0, pa.resource_dir("piano", "scores"))
    extensions = (".txt",) if mode == "fret" else (".txt", ".mid", ".midi")
    for directory in dirs:
        if os.path.isdir(directory):
            out.extend(os.path.join(directory, name) for name in sorted(os.listdir(directory))
                       if name.lower().endswith(extensions))
    return out


def calibration_summary(data, page, mode):
    shared = data.get("wheel_page")
    slots = ga.page_slots(data, shared or page) or ()
    count = sum(bool(xy) for xy in slots)
    total = len(ga.coords_for(data, page, mode, warn=None))
    if shared:
        kind = "随游戏窗口移动" if data["pages"][shared].get("relative") else "绝对坐标"
        return (f"当前第 {page} 页使用共用圆盘，已校准 {count}/6 个扇区（{kind}）。"
                f"和弦与品格所有页通用，{ga.MODE_NAMES[mode]}模式可用名称共 {total} 个。")
    summary = f"当前第 {page} 页已校准 {count}/6 个扇区，跨页可用名称共 {total} 个"
    if not total:
        return summary + "（还没校准，仍可试听）"
    return summary + "（含复用坐标）"


def export_chord_sheet(midi_path, output_path):
    """导出与圆盘试听相同的和弦谱，返回小节数。"""
    if not os.fspath(midi_path).lower().endswith((".mid", ".midi")):
        raise ValueError("请选择 .mid 或 .midi 文件。")
    if not os.fspath(output_path).lower().endswith(".txt"):
        raise ValueError("和弦谱必须保存为 .txt 文件。")
    if os.path.exists(output_path) and os.path.samefile(midi_path, output_path):
        raise ValueError("不能覆盖原 MIDI 文件。")
    _sheet, progression, text = ga.midi_to_sheet(midi_path)
    pa.write_text_atomic(output_path, text)
    return len(progression)


def enable_tk_scaling(root):
    """高分屏下让 Tk 字号正常。"""
    try:
        dpi = ctypes.windll.user32.GetDpiForWindow(root.winfo_id())
        if dpi:
            root.tk.call("tk", "scaling", dpi / 72.0)
    except Exception:
        pass


class App:
    def __init__(self, root: tk.Tk, recent_path=None):
        self.root = root
        self.recent_path = recent_path or os.path.join(pa.default_state_dir(), "guitar_recent.json")
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.playing = False
        self.closing = False
        self.thread = None
        self.sender = None
        self.page_count = {"chord": 4, "fret": 5}

        self.mode = tk.StringVar(value="keys")
        self.path = tk.StringVar()
        self.speed = tk.DoubleVar(value=1.0)
        self.countdown = tk.IntVar(value=3)
        self.window_title = tk.StringVar(value="异环")
        self.ignore_focus = tk.BooleanVar(value=False)
        self.loop = tk.BooleanVar(value=False)

        # 键盘模式
        self.hold = tk.DoubleVar(value=0.12)
        self.sustain = tk.BooleanVar(value=False)
        self.transpose = tk.IntVar(value=0)
        self.melody = tk.BooleanVar(value=False)

        # 圆盘模式
        self.hover = tk.DoubleVar(value=0.05)
        self.switch_lead = tk.DoubleVar(value=0.45)
        self.page = tk.IntVar(value=1)

        root.title("吉他自动弹奏 · NTE")
        enable_tk_scaling(root)

        outer = ttk.Frame(root)
        outer.pack(fill="both", expand=True, padx=12, pady=10)

        # 玩法
        row = ttk.LabelFrame(outer, text="玩法")
        row.pack(fill="x", pady=(0, 8))
        self.mode_buttons = []
        for value, label in MODES:
            button = ttk.Radiobutton(row, text=label, value=value, variable=self.mode,
                                     command=self.on_mode_change)
            button.pack(side="left", padx=(10, 18), pady=6)
            self.mode_buttons.append(button)
        ttk.Label(row, text="（游戏里先切到对应界面）", foreground="#666").pack(side="left")

        # 曲谱
        row = ttk.Frame(outer)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="曲谱").pack(side="left")
        self.combo = ttk.Combobox(row, textvariable=self.path, width=44)
        self.combo.pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="浏览…", command=self.browse).pack(side="left")
        ttk.Button(row, text="刷新", command=self.refresh_songs).pack(side="left", padx=4)
        self.export_btn = ttk.Button(row, text="导出和弦谱", command=self.export_sheet)
        self.export_btn.pack(side="left")

        # 参数
        self.param_box = ttk.Frame(outer)
        self.param_box.pack(fill="x", pady=6)
        self.key_frame = self._build_key_params(self.param_box)
        self.wheel_frame = self._build_wheel_params(self.param_box)
        self.calibration = CalibrationPanel(self.param_box, self)

        row = ttk.Frame(outer)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="速度").pack(side="left")
        ttk.Spinbox(row, from_=0.3, to=3.0, increment=0.05, textvariable=self.speed,
                    width=6).pack(side="left", padx=(2, 12))
        ttk.Label(row, text="倒计时").pack(side="left")
        ttk.Spinbox(row, from_=0, to=30, textvariable=self.countdown,
                    width=4).pack(side="left", padx=(2, 12))
        ttk.Label(row, text="前台窗口含").pack(side="left")
        self.window_combo = ttk.Combobox(row, textvariable=self.window_title, width=14)
        self.window_combo.pack(side="left", fill="x", expand=True, padx=(2, 6))
        self.scan_btn = ttk.Button(row, text="扫描窗口", command=self.scan_windows)
        self.scan_btn.pack(side="left", padx=(0, 6))
        ttk.Checkbutton(row, text="不检查前台", variable=self.ignore_focus).pack(side="left")
        ttk.Checkbutton(row, text="循环", variable=self.loop).pack(side="left", padx=10)

        self.privileges = ui.PrivilegeBar(outer, "guitar", self.log, self.on_close)
        self.privileges.row.pack(fill="x", pady=3)

        # 按钮
        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(8, 4))
        self.preview_btn = ttk.Button(row, text="试听（不按键）", command=self.preview)
        self.preview_btn.pack(side="left", padx=(0, 6))
        self.start_btn = ttk.Button(row, text="▶ 开始演奏", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(row, text="■ 停止 (F12)", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        ttk.Button(row, text="键位/圆盘表", command=self.show_mapping).pack(side="left")
        ttk.Button(row, text="环境检查", command=self.diagnose).pack(side="left", padx=6)
        ttk.Button(row, text="打开曲谱夹", command=self.open_folder).pack(side="left")

        # 日志
        box = ttk.Frame(outer)
        box.pack(fill="both", expand=True, pady=(8, 0))
        self.logbox = tk.Text(box, height=16, wrap="word", state="disabled",
                              font=("Consolas", 9))
        sb = ttk.Scrollbar(box, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        self.logbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        self.status = tk.StringVar(value="点「试听（不按键）」查看静音时间轴。试听不操作键鼠，无需校准。")
        self.progress, self.time_label = ui.progress_row(root, outer, self.status)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._poll_id = self.root.after(80, self._poll)
        self.on_mode_change()
        root.update_idletasks()
        ui.fit_controls(root, self.logbox, max(720, self.calibration.winfo_reqwidth() + 24), 600)

    # ---------- UI ----------
    def _build_key_params(self, parent):
        frame = ttk.LabelFrame(parent, text="钢琴键模式参数")
        ttk.Label(frame, text="按住时长").pack(side="left", padx=(10, 2), pady=6)
        ttk.Spinbox(frame, from_=0.02, to=2.0, increment=0.02, textvariable=self.hold,
                    width=5).pack(side="left")
        ttk.Checkbutton(frame, text="按实际时长（长音）", variable=self.sustain).pack(side="left", padx=8)
        ttk.Label(frame, text="移调").pack(side="left", padx=(8, 2))
        ttk.Spinbox(frame, from_=-24, to=24, textvariable=self.transpose,
                    width=4).pack(side="left")
        ttk.Checkbutton(frame, text="只弹旋律", variable=self.melody).pack(side="left", padx=8)
        ttk.Label(frame, text="（音域 E3~D#6，超出自动折叠）", foreground="#666").pack(side="left")
        return frame

    def _build_wheel_params(self, parent):
        frame = ttk.LabelFrame(parent, text="圆盘参数")
        ttk.Label(frame, text="页码").pack(side="left", padx=(10, 2), pady=6)
        self.page_spin = ttk.Spinbox(frame, from_=1, to=4, textvariable=self.page, width=4)
        self.page_spin.pack(side="left")
        ttk.Label(frame, text="悬停延时").pack(side="left", padx=(12, 2))
        ttk.Spinbox(frame, from_=0.0, to=0.5, increment=0.01, textvariable=self.hover,
                    width=5).pack(side="left")
        ttk.Label(frame, text="翻页提前").pack(side="left", padx=(12, 2))
        ttk.Spinbox(frame, from_=0.1, to=2.0, increment=0.05, textvariable=self.switch_lead,
                    width=5).pack(side="left")
        return frame

    def log(self, msg):
        self.q.put(str(msg))

    def _on_progress(self, elapsed, total):
        self.q.put(("progress", elapsed, total))

    def _poll(self):
        self._drain_log()
        if not self.closing or self.playing:
            self._poll_id = self.root.after(80, self._poll)

    def _drain_log(self):
        try:
            while True:
                text = self.q.get_nowait()
                if text is None:
                    self._finish()
                    if self.closing:
                        return
                    continue
                if isinstance(text, tuple):
                    if text[0] == "progress":
                        ui.set_progress(self.progress, self.time_label, text[1], text[2])
                    elif text[0] == "status" and not self.stop_evt.is_set():
                        self.status.set(text[1])
                    elif text[0] == "uac" and not self.closing:
                        self.privileges.prompt()
                    continue
                self.logbox.configure(state="normal")
                self.logbox.insert("end", text + "\n")
                self.logbox.see("end")
                self.logbox.configure(state="disabled")
        except queue.Empty:
            pass

    def log_stream(self, text):
        for line in str(text).splitlines():
            self.log(line)

    def refresh_songs(self):
        mode = self.mode.get()
        recent = pa.load_recent_scores(self.recent_path)
        extensions = (".txt",) if mode == "fret" else (".txt", ".mid", ".midi")
        sample = SAMPLES[mode]
        items = ui.score_choices(HERE, recent, [sample] + songs_for(mode), extensions)
        items = [p for p in items if matches_mode(p, mode)]
        self.combo.configure(values=items)
        cur = self.path.get()
        if not cur.strip():
            self.path.set(ui.initial_score(HERE, items, sample))
        elif os.path.normcase(os.path.abspath(cur)) not in {os.path.normcase(p) for p in items}:
            self.path.set(items[0] if items else "")

    def _remember(self, path):
        try:
            pa.record_recent_score(self.recent_path, path)
        except (OSError, ValueError) as exc:
            self.log(f"无法保存最近曲谱：{exc}")
        else:
            self.refresh_songs()

    def scan_windows(self):
        titles = pa.list_visible_windows()
        self.window_combo.configure(values=titles)
        self.log(f"扫描窗口：找到 {len(titles)} 个可见窗口标题。")

    def on_mode_change(self):
        mode = self.mode.get()
        if mode == "keys":
            self.key_frame.pack(fill="x", pady=2)
            self.wheel_frame.pack_forget()
            self.calibration.pack_forget()
        else:
            self.key_frame.pack_forget()
            self.wheel_frame.pack(fill="x", pady=2)
            self.calibration.pack(fill="x", pady=2)
            self.page_spin.configure(to=self.page_count[mode])
            if not self.page_spin.get().isdigit() or not 1 <= self.page.get() <= self.page_count[mode]:
                self.page.set(1)
        self.refresh_songs()

    def browse(self):
        fret = self.mode.get() == "fret"
        types = [("品格谱", "*.txt")] if fret else [("曲谱", "*.txt *.mid *.midi")]
        path = filedialog.askopenfilename(initialdir=SONGS,
                                          filetypes=types)
        if path:
            if not matches_mode(path, self.mode.get()):
                message = ("品格圆盘仅支持 .txt 品格谱。" if fret else
                           "曲谱与当前玩法不匹配，请切换到对应玩法后重新选择。")
                messagebox.showinfo("曲谱格式", message)
                return
            self.path.set(path)
            self._remember(path)

    def export_sheet(self):
        if self.mode.get() != "chord":
            messagebox.showinfo("导出和弦谱", "请切换到「和弦圆盘」，再选择 MIDI 文件。")
            return
        path = self.path.get().strip()
        if not path.lower().endswith((".mid", ".midi")) or not os.path.isfile(path):
            messagebox.showinfo("导出和弦谱", "请选择已有的 .mid 或 .midi 文件。")
            return
        dest = filedialog.asksaveasfilename(
            title="导出和弦谱", initialdir=os.path.dirname(os.path.abspath(path)),
            initialfile=os.path.splitext(os.path.basename(path))[0] + "_chords.txt",
            defaultextension=".txt", filetypes=[("和弦谱", "*.txt")])
        if not dest:
            return
        try:
            count = export_chord_sheet(path, dest)
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self._remember(path)
        self.log(f"已导出和弦谱（{count} 小节）：{dest}")
        if not self.playing:
            self.status.set(f"和弦谱已保存至 {dest}")

    def open_folder(self):
        try:
            os.startfile(SONGS)
        except Exception as e:
            self.log(f"打不开文件夹：{e}")

    # ---------- 播放 ----------
    def _load_wheel_sheet(self, path, mode):
        """圆盘模式的谱子：.txt 直接读；MIDI 自动配和弦（仅和弦模式）。"""
        if path.lower().endswith((".mid", ".midi")):
            if mode == "fret":
                raise ValueError(
                    "品格模式需要 .txt 品格谱；MIDI 请用「和弦圆盘」（自动配和弦）"
                    "或「钢琴键模式」。")
            sheet, prog, _text = ga.midi_to_sheet(path)
            self.log("已从 MIDI 自动配和弦：" + "  ".join(prog[:24])
                     + ("  …" if len(prog) > 24 else ""))
            return sheet
        return ga.read_sheet(path, default_mode=mode)

    def _guard(self, cfg):
        window = None if cfg["ignore_focus"] else cfg["window"]
        if window is not None and not window.strip():
            raise ValueError("前台检查已开启，请先扫描窗口或填写游戏标题。")
        target = cfg["target"] = ui.check_playback_window(window)
        ui.check_privilege(target, self.privileges.elevated, self.log)
        if cfg["ignore_focus"]:
            return lambda: ui.check_playback_window(None)  # 仍不向工具自身发送输入
        return ui.foreground_guard(window, target)

    def start(self):
        if self.playing or self.calibration.active:
            return
        if not self.ignore_focus.get() and not self.window_title.get().strip():
            messagebox.showwarning("请选择目标窗口", "前台检查已开启，请先扫描窗口或填写游戏标题。")
            return
        path = self.path.get().strip()
        if not path:
            messagebox.showwarning("没有曲谱", "先选一个曲谱文件。")
            return
        if not os.path.isfile(path):
            messagebox.showwarning("文件不存在", path)
            return
        mode = self.mode.get()
        sheet = None
        if mode in ("chord", "fret"):
            if self.calibration.draft:
                messagebox.showwarning("待保存的校准", "演奏前请先保存校准或放弃草稿。")
                return
            try:
                sheet = self._load_wheel_sheet(path, mode)
            except Exception as e:
                messagebox.showerror("谱子读不了", str(e))
                return
            if sheet.mode != mode:
                messagebox.showwarning("模式不一致", f"请先切换到「{MODE_LABEL[sheet.mode]}」。")
                return
        try:
            cfg = self._config(path, mode, sheet)
        except (tk.TclError, ValueError, OverflowError) as exc:
            messagebox.showerror("参数无效", f"请检查速度、倒计时及当前玩法的参数。\n{exc}")
            return
        if sheet is not None and not self._check_calibration(cfg):
            return
        self._remember(path)
        ui.set_progress(self.progress, self.time_label, 0, 0)
        self.stop_evt = threading.Event()
        self.playing = True
        self.set_busy(True)
        self.status.set("准备演奏…… F12 可急停")
        self.thread = threading.Thread(target=self._run, args=(cfg,), daemon=True)
        self.thread.start()

    def _check_calibration(self, cfg):
        """倒计时前在主线程确认风险，本轮只用已核对的坐标。"""
        try:
            data = ga.load_chords()
        except (OSError, ValueError) as exc:
            messagebox.showerror("无法读取校准文件", f"{exc}\n请直接重新校准，保存时将保留损坏的原文件或备份。")
            return False
        coords = ga.coords_for(data, cfg["page"], cfg["mode"], warn=self.log)
        if not coords:
            messagebox.showwarning("尚未校准", "请先按窗口自动估算或做 2 点快速校准，验证后保存。只试听无需校准。")
            return False
        blocks = cfg["sheet"].blocks
        missing = sorted({name for name, _, _ in blocks} - set(coords))
        if missing:
            messagebox.showwarning("缺少坐标", f"请核对玩法并校准以下位置：{', '.join(missing)}")
            return False
        warnings = ga.calibration_warnings(data, cfg["page"], {p for _, _, p in blocks})
        if warnings:
            detail = "\n".join(warnings)
            self.log(detail)
            if not messagebox.askyesno("请核对圆盘坐标", detail + "\n\n鼠标可能点错位置，建议先重新校准。仍要演奏吗？",
                                       icon="warning", default="no"):
                return False
        cfg["coords"] = coords
        cfg["calibration"] = data
        return True

    def _config(self, path, mode, sheet):
        """在主线程读取本轮参数，工作线程只接收普通 Python 数据。"""
        cfg = {
            "mode": mode,
            "path": path,
            "speed": self.speed.get(),
            "countdown": self.countdown.get(),
            "window": self.window_title.get().strip(),
            "ignore_focus": self.ignore_focus.get(),
            "loop": self.loop.get(),
            "sheet": sheet,
        }
        if not cfg["ignore_focus"] and not cfg["window"]:
            raise ValueError("前台检查已开启，请先扫描窗口或填写游戏标题。")
        if not math.isfinite(cfg["speed"]) or cfg["speed"] <= 0 or cfg["countdown"] < 0:
            raise ValueError("速度必须大于 0，倒计时应为非负整数。")
        if mode == "keys":
            cfg.update(hold=self.hold.get(), sustain=self.sustain.get(),
                       transpose=self.transpose.get(), melody=self.melody.get())
            if not math.isfinite(cfg["hold"]) or cfg["hold"] <= 0:
                raise ValueError("按住时长必须大于 0。")
        else:
            cfg.update(hover=self.hover.get(), switch_lead=self.switch_lead.get(),
                       page=str(self.page.get()))
            if not 1 <= int(cfg["page"]) <= self.page_count[mode]:
                raise ValueError("起始页码超出当前圆盘的范围。")
            if any(not math.isfinite(t) or t < 0 for t in (cfg["hover"], cfg["switch_lead"])):
                raise ValueError("悬停延时和翻页提前量应为非负秒数。")
        return cfg

    def _run(self, cfg):
        needs_uac = False
        try:
            pa.start_panic(self.stop_evt)
            if cfg["mode"] == "keys":
                self._play_keys(cfg)
            else:
                self._play_wheel(cfg)
        except (OSError, ValueError, RuntimeError) as exc:
            needs_uac = isinstance(exc, ui.ElevationRequired)
            self.stop_evt.set()
            self.log(f"演奏中断：{exc}")
        except Exception:
            self.stop_evt.set()
            self.log(traceback.format_exc())
        finally:
            self.q.put(None)  # 让主线程收尾（不跨线程碰 Tk）
            if needs_uac:
                self.q.put(("uac",))

    def _finish(self):
        self.playing = False
        self.set_busy(False)
        if not self.stop_evt.is_set():
            self.status.set("演奏结束。")
        else:
            self.status.set("已停止。请查看日志。")
            ui.set_progress(self.progress, self.time_label, 0, 0)
        self.stop_evt.set()  # 结束本轮的 F12 监听
        self.sender = None
        if self.closing:
            self.root.destroy()

    def _countdown(self, cfg, events):
        if not events:
            raise ValueError("当前曲谱没有可执行的动作。")
        total = pa.checked_number(events[-1][0] / cfg["speed"], "演奏时长", allow_zero=True)
        self._on_progress(0.0, total)
        for i in range(cfg["countdown"], 0, -1):
            self.q.put(("status", f"{i} 秒后开始，请切到游戏窗口……"))
            if self.stop_evt.wait(1):
                return False
        if self.stop_evt.is_set():
            return False
        self.q.put(("status", "演奏中…… F12 可急停"))
        return True

    def _play_keys(self, cfg):
        path = cfg["path"]
        if path.lower().endswith((".mid", ".midi")):
            timeline = pa.read_midi(path)
        else:
            timeline, _base = pa.read_score(path, gk.BASE)
        transpose = cfg["transpose"]
        if transpose:
            timeline = [(t, d, m + transpose) for t, d, m in timeline]
        if cfg["melody"]:
            before = len(timeline)
            timeline = pa.thin_chords(timeline, 1)
            self.log(f"只弹旋律：{before} → {len(timeline)} 个音符")
        if not timeline:
            raise ValueError("曲谱中没有音符。")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            gk.show(timeline)
        self.log(buf.getvalue().strip())
        actions = gk.build_actions(timeline, cfg["hold"], cfg["sustain"])
        if not self._countdown(cfg, actions):
            return
        guard = self._guard(cfg)
        guard()
        sender = gk.Sender()
        self.sender = sender
        try:
            pa.play(actions, cfg["speed"], 0.0, self.stop_evt, sender,
                    guard=guard, loop=cfg["loop"], on_progress=self._on_progress)
        finally:
            sender.release_all()

    def _play_wheel(self, cfg):
        path = cfg["path"]
        sheet = cfg["sheet"]
        sheet.mode = cfg["mode"]
        if cfg["page"]:
            sheet.page = cfg["page"]
        events = ga.build_events(sheet, cfg["hover"], cfg["switch_lead"],
                                 start_page=sheet.page, speed=cfg["speed"])
        beats = sum(b for _n, b, _p in sheet.blocks)
        switches = sum(1 for _t, k, _v in events if k == "switch")
        extra = f"，含 {switches} 次翻页" if switches else ""
        self.log(f"谱子：{os.path.basename(path)}（{ga.MODE_NAMES[sheet.mode]}模式，"
                 f"起始第 {sheet.page} 页{extra}）")
        self.log(f"速度：{sheet.tempo:g} BPM，{beats:g} 拍，pattern={sheet.pattern!r}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ga.show_events(events)
        self.log(buf.getvalue().strip())
        if not self._countdown(cfg, events):
            return
        guard = self._guard(cfg)
        guard()
        sender = ga.GuitarSender(cfg["coords"], page=sheet.page, hover=cfg["hover"], mode=sheet.mode)
        sender.bind_window(cfg["calibration"], cfg["page"], cfg["target"], self.log)
        self.sender = sender
        while not self.stop_evt.is_set():
            sender.play_events(events, cfg["speed"], self.stop_evt,
                               guard=guard, on_progress=self._on_progress)
            if not cfg["loop"] or self.stop_evt.is_set():
                break
            # 上一轮可能停在其他页，下一轮从实际页码计算开头的翻页动作。
            events = ga.build_events(sheet, cfg["hover"], cfg["switch_lead"],
                                     start_page=sender.page, speed=cfg["speed"])
            self.log("循环中…（F12 停止）")

    def set_busy(self, busy):
        self.privileges.set_busy(busy)
        for widget in [self.start_btn, self.page_spin, *self.mode_buttons]:
            widget.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.calibration.refresh()

    def stop(self):
        if self.calibration.active:
            self.calibration.cancel()
            return
        self.stop_evt.set()
        self.status.set("正在停止……")

    def preview(self):
        path = self.path.get().strip()
        if not path or not os.path.isfile(path):
            messagebox.showwarning("没有曲谱", "先选一个曲谱文件。")
            return
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                speed = self.speed.get()
                if not math.isfinite(speed) or speed <= 0:
                    raise ValueError("速度必须大于 0。")
                if self.mode.get() == "keys":
                    if path.lower().endswith((".mid", ".midi")):
                        timeline = pa.read_midi(path)
                    else:
                        timeline, _b = pa.read_score(path, gk.BASE)
                    if self.transpose.get():
                        timeline = [(t, d, m + self.transpose.get()) for t, d, m in timeline]
                    if self.melody.get():
                        timeline = pa.thin_chords(timeline, 1)
                    if not timeline:
                        raise ValueError("曲谱中没有音符。")
                    gk.show(timeline)
                    events = gk.build_actions(timeline, self.hold.get(), self.sustain.get())
                    print(f"动作数：{len(events)}")
                else:
                    sheet = self._load_wheel_sheet(path, self.mode.get())
                    sheet.mode = self.mode.get()
                    page = str(self.page.get())
                    events = ga.build_events(sheet, self.hover.get(), self.switch_lead.get(),
                                             start_page=page, speed=speed)
                    ga.show_events(events)
                    try:
                        print(calibration_summary(ga.load_chords(), page, sheet.mode))
                    except (OSError, ValueError) as exc:
                        print(f"无法读取校准文件：{exc}。仅试听无需校准。")
        except Exception as e:
            self.log(f"试听失败：{e}")
            return
        self._remember(path)
        if not self.playing:
            ui.set_progress(self.progress, self.time_label, 0, events[-1][0] / speed if events else 0)
            self.status.set(f"已试听 {os.path.basename(path)}，共 {len(events)} 个动作。未操作键鼠。")
        self.log(buf.getvalue().strip())

    # ---------- 诊断 ----------
    def show_mapping(self):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                if self.mode.get() == "keys":
                    gk.print_mapping()
                else:
                    ga.print_mapping(str(self.page.get()), self.mode.get())
        except (OSError, ValueError) as exc:
            self.log(f"无法读取校准文件 {ga.CHORDS_FILE}：{exc}")
            return
        self.log(buf.getvalue().rstrip())

    def diagnose(self):
        lines = []
        lines.append(f"本进程 PID={os.getpid()}，权限={pa.privilege_label(self.privileges.elevated)}")
        lines.append(f"前台窗口：「{pa.foreground_title()}」")
        keyword = self.window_title.get().strip()
        hwnd = pa.find_window(keyword, exclude_pid=os.getpid()) if keyword else 0
        if hwnd:
            lines.append(f"游戏窗口 hwnd={hwnd}，pid={pa.window_pid(hwnd)}，"
                         f"权限={pa.privilege_label(ui.window_elevation(hwnd))}")
        else:
            lines.append("没找到标题包含「%s」的窗口" % self.window_title.get())
        lines.append(f"校准文件：{ga.CHORDS_FILE}")
        try:
            data = ga.load_chords()
        except (OSError, ValueError) as exc:
            lines.append(f"读取失败：{exc} 请直接重新校准，保存时会保留损坏的原文件或备份。")
            self.log("\n".join(lines))
            return
        pages = ga.calibrated_pages(data)
        lines.append(f"已校准页：{', '.join(sorted(pages)) if pages else '（无）'}")
        if self.mode.get() != "keys":
            try:
                page = str(self.page.get())
                lines.append(calibration_summary(data, page, self.mode.get()))
                lines.extend(ga.calibration_warnings(data, page, pages))
            except (tk.TclError, ValueError) as e:
                lines.append(f"取坐标失败：{e}")
        self.log("\n".join(lines))

    def on_close(self):
        self.closing = True
        self.calibration.cancel()
        self.stop_evt.set()
        if not self.playing:
            self.root.after_cancel(self._poll_id)
            self.root.destroy()


def main():
    root = tk.Tk()
    app = App(root)
    import argparse
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--self-check", action="store_true")
    args, _ = ap.parse_known_args()
    if args.self_check:
        root.after(300, app.on_close)
    root.mainloop()


if __name__ == "__main__":
    pa.cli_common.configure_utf8()
    main()
