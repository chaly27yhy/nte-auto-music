"""圆盘校准。只在校准期间轮询四个快捷键，所有 Tk 操作均在主线程。"""

import ctypes
from ctypes import wintypes as wt
import math
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

if __package__:
    from . import guitar_auto as ga
else:
    import guitar_auto as ga
import gui_common as ui
import piano_auto as pa


HOTKEYS = {"cancel": (0x7B, 0x1B), "undo": (0x08,), "record": (0x77,)}


def pressed_keys():
    # 只读取键是否按下的高位，按住不连录。F12 是系统保留键，不抢占系统热键。
    return {action for action, keys in HOTKEYS.items()
            if any(ga.USER32.GetAsyncKeyState(vk) & 0x8000 for vk in keys)}


class Overlay:
    """左上角置顶提示，避免在游戏上方弹出可激活的对话框。"""
    def __init__(self, root, rect):
        win = self.window = tk.Toplevel(root)
        try:
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.attributes("-alpha", 0.96)
            bg = "#132c40"
            win.configure(bg=bg, padx=16, pady=10)
            self.title = tk.Label(win, bg=bg, fg="#89ead7", anchor="w",
                                  font=("Microsoft YaHei UI", 12, "bold"), width=32)
            self.title.pack(fill="x")
            self.hint = tk.Label(win, bg=bg, fg="white", anchor="w", justify="left",
                                 font=("Microsoft YaHei UI", 10))
            self.hint.pack(fill="x", pady=(3, 0))
            win.update_idletasks()
            u = ga.USER32
            u.GetAncestor.argtypes = (wt.HWND, wt.UINT)
            u.GetAncestor.restype = wt.HWND
            u.GetWindowLongW.argtypes = (wt.HWND, ctypes.c_int)
            u.GetWindowLongW.restype = wt.LONG
            u.SetWindowLongW.argtypes = (wt.HWND, ctypes.c_int, wt.LONG)
            u.SetWindowLongW.restype = wt.LONG
            u.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wt.UINT)
            u.SetWindowPos.restype = wt.BOOL
            u.ShowWindow.argtypes = (wt.HWND, ctypes.c_int)
            u.ShowWindow.restype = wt.BOOL
            hwnd = self.hwnd = u.GetAncestor(win.winfo_id(), 2)  # GA_ROOT，实际顶层窗口
            style = u.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
            # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
            u.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80 | 0x20)
            if not u.GetWindowLongW(hwnd, -20) & 0x08000000:
                raise RuntimeError("无法创建不抢焦点的校准提示。")
            # 使用 SW_SHOWNOACTIVATE 替代 deiconify()，避免在空桌面或无焦点环境下被系统激活。
            self.position(rect)
            u.ShowWindow(hwnd, 4)
            win.update_idletasks()
        except Exception:
            win.destroy()
            raise

    def position(self, rect):
        x, y = rect[:2] if rect else (0, 0)
        # 支持副屏的负坐标，SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED。
        if not ga.USER32.SetWindowPos(self.hwnd, -1, x + 20, y + 20, 0, 0, 0x31):
            raise ctypes.WinError(ctypes.get_last_error())

    def show(self, title, hint):
        self.title.configure(text=title)
        self.hint.configure(text=hint)

    def close(self):
        self.window.destroy()


class CalibrationPanel(ttk.LabelFrame):
    """先在内存生成 6 个点。仅点击保存才覆盖校准，取消时保留上一份草稿。"""
    def __init__(self, parent, app):
        super().__init__(parent, text="圆盘校准  ·  校准一页，和弦与品格的所有页通用")
        self.app = app
        self.draft = None
        self.operation = None
        self.timer = self.overlay = None
        row = ttk.Frame(self)
        row.pack(fill="x", padx=8, pady=(5, 3))
        self.auto_btn = ttk.Button(row, text="按窗口自动估算", command=self.estimate)
        ttk.Style(self).configure("Quick.TButton", foreground="#07695f",
                                  font=("Microsoft YaHei UI", 9, "bold"))
        self.quick_btn = ttk.Button(row, text="2 点快速校准（上 + 下）", command=self.record,
                                   style="Quick.TButton")
        self.six_btn = ttk.Button(row, text="逐点 6 扇区", command=lambda: self.record("six"))
        self.sector = ttk.Combobox(row, values=ga.WHEEL_ORDER, width=5, state="readonly")
        self.sector.current(0)
        self.single_btn = ttk.Button(row, text="单扇区重录", command=lambda: self.record("single"))
        for button in (self.auto_btn, self.quick_btn, self.six_btn, self.sector, self.single_btn):
            button.pack(side="left", padx=(0, 6))
        row = ttk.Frame(self)
        row.pack(fill="x", padx=8, pady=(2, 6))
        self.verify_btn = ttk.Button(row, text="验证圆盘（仅悬停）", command=self.verify)
        self.save_btn = ttk.Button(row, text="保存校准", command=self.save)
        self.discard_btn = ttk.Button(row, text="放弃草稿", command=self.discard)
        for button in (self.verify_btn, self.save_btn, self.discard_btn):
            button.pack(side="left", padx=(0, 6))
        self.hint = tk.StringVar(value="F8 记录  ·  Backspace 撤销  ·  F12 / Esc 取消")
        ttk.Label(row, textvariable=self.hint, foreground="#09645e").pack(side="left", padx=(2, 0))
        self.refresh()

    @property
    def active(self):
        return self.operation is not None

    def refresh(self):
        busy = self.active or self.app.playing
        for btn in (self.auto_btn, self.quick_btn, self.six_btn, self.single_btn, self.verify_btn):
            btn.configure(state="disabled" if busy else "normal")
        self.sector.configure(state="disabled" if busy else "readonly")
        for btn in (self.save_btn, self.discard_btn):
            btn.configure(state="disabled" if busy or not self.draft else "normal")

    def _settings(self):
        self.mode = self.app.mode.get()
        self.page = ga.validate_page(self.app.page.get(), self.mode)
        self.keyword = self.app.window_title.get().strip()
        if not self.keyword and not self.app.ignore_focus.get():
            raise ValueError("前台检查已开启，请先扫描窗口或填写游戏标题。")

    def _game_window(self):
        if not self.keyword:
            return 0
        return pa.find_window(self.keyword, exclude_pid=os.getpid())

    def _stage(self, data, points, rect, label):
        self.draft = ga.with_calibration(data, self.page, self.mode, points, rect)
        kind = "随窗口移动" if rect else "绝对坐标"
        self.hint.set(f"6 点待保存  ·  {kind}")
        self.app.log(f"{label}完成（{kind}）。请先验证，确认六格都高亮后再保存。")
        self.app.log("  ".join(f"{name} ({x}, {y})" for name, (x, y) in zip(ga.WHEEL_ORDER, points)))
        self.app.status.set("校准草稿未写入文件。请点「验证圆盘（仅悬停）」并切回游戏。")
        self.refresh()

    def estimate(self):
        if self.active or self.app.playing:
            return
        try:
            self._settings()
            hwnd = self._game_window()
            if not hwnd:
                raise ValueError("请先扫描并选择游戏窗口，保持游戏窗口可见。")
            rect = ga.client_rect(hwnd)
            points = ga.estimate_wheel(rect)
            self._stage(ga.load_for_calibration(self.app.log), points, rect, "按窗口估算")
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showwarning("无法自动估算", str(exc) + "\n也可使用 2 点快速校准。")

    def save(self):
        if self.active or self.app.playing or not self.draft:
            return
        try:
            ga.save_chords(self.draft)
        except (OSError, ValueError) as exc:
            messagebox.showerror("保存校准失败", f"已保留草稿，可重试。\n{exc}")
            return
        self.draft = None
        self.hint.set("已保存  ·  和弦与品格共用 6 个扇区")
        self.app.status.set("圆盘校准已保存，可用于和弦与品格的所有页。")
        self.app.log(f"已保存圆盘校准到 {ga.CHORDS_FILE}")
        self.refresh()

    def discard(self):
        if self.active or self.app.playing:
            return
        self.draft = None
        self.hint.set("F8 记录  ·  Backspace 撤销  ·  F12 / Esc 取消")
        self.app.status.set("已放弃草稿，原有校准未更改。")
        self.refresh()

    def record(self, kind="quick"):
        if self.active or self.app.playing:
            return
        try:
            self._settings()
            self.source = self.draft or ga.load_for_calibration(self.app.log)
            self.order = {"quick": (0, 3), "six": tuple(range(6)),
                          "single": (self.sector.current(),)}[kind]
            if kind == "single":
                self._six_slots()
            self.points = []
            self._begin(kind)
            self._prompt()
        except (OSError, ValueError, RuntimeError, tk.TclError) as exc:
            self._end()
            messagebox.showwarning("无法开始校准", str(exc))

    def verify(self):
        if self.active or self.app.playing:
            return
        try:
            self._settings()
            self.source = self.draft or ga.load_chords()
            self._six_slots()
            seconds = self.app.countdown.get()
            if seconds < 0:
                raise ValueError("倒计时应为非负整数。")
            self.index = 0
            self.next_move = time.perf_counter() + max(1, seconds)
            self._begin("verify")
        except (OSError, ValueError, RuntimeError, tk.TclError, OverflowError) as exc:
            self._end()
            messagebox.showwarning("无法验证圆盘", str(exc))

    def _six_slots(self, rect=None):
        slots = ga.wheel_slots(self.source, self.page, rect)
        if not slots or len(slots) != 6 or not all(slots):
            raise ValueError("没有完整的 6 个扇区。请先按窗口估算或使用 2 点快速校准。")
        return list(slots)

    def _begin(self, operation):
        self.target = self.rect = None
        self.guard_title = None if self.app.ignore_focus.get() else self.keyword
        self.overlay = Overlay(self.app.root, ga.client_rect(self._game_window()))
        self.operation = operation
        self.app.set_busy(True)
        self.held = pressed_keys()
        self.timer = self.after(15, self._tick)

    def _end(self, message=None):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None
        self.operation = None
        self.app.set_busy(False)
        if message:
            self.app.status.set(message)
            self.app.log(message)

    def cancel(self):
        if self.active:
            self._end("已取消圆盘操作，未写入校准文件。")

    def _prompt(self, issue=None):
        index = len(self.points)
        sector = ga.WHEEL_ORDER[self.order[index]]
        title = f"第 {index + 1} / {len(self.order)} 点    ·    将鼠标移到「{sector}」"
        hint = "F8 记录   ·   Backspace 撤销   ·   F12 / Esc 取消"
        self.overlay.show(title, (issue + "\n" if issue else "") + hint)
        self.app.status.set(issue or f"切回游戏，{title}，按 F8 记录。")

    def _check_window(self):
        try:
            hwnd = ui.check_playback_window(self.guard_title)
        except RuntimeError as exc:
            if self.operation == "verify":
                raise RuntimeError("请将选定的游戏窗口切到前台后再验证。") from exc
            raise RuntimeError("请切回选定的游戏窗口，再按 F8。") from exc
        if self.target is not None and self.target != hwnd:
            raise RuntimeError("前台窗口已切换，请返回原游戏窗口。")
        rect = ga.client_rect(hwnd)
        if self.target is None:
            self.target, self.rect = hwnd, rect
            self.overlay.position(rect)
        elif self.rect != rect:
            raise RuntimeError("游戏窗口位置已改变，请取消后重新开始。")
        return hwnd

    def _capture(self):
        try:
            self._check_window()
            point = ga.cursor_pos()
            if self.rect:
                ga.relative_positions([point], self.rect)
            if point in self.points:
                raise ValueError("与已记录位置重复，请移动鼠标再按 F8。")
            points = self.points + [point]
            if len(points) < len(self.order):
                self.points = points
                self._prompt()
                return
            if self.operation == "quick":
                points = ga.hexagon_from_two_points(*points)
            elif self.operation == "single":
                points = self._six_slots(self.rect)
                points[self.order[0]] = point
            self._stage(self.source, points, self.rect, "手动校准")
        except (ValueError, RuntimeError) as exc:
            self._prompt(str(exc))
            return
        self._end()

    def _verify_step(self):
        now = time.perf_counter()
        if now < self.next_move:
            if not self.index:
                seconds = math.ceil(self.next_move - now)
                self.overlay.show(f"{seconds} 秒后开始悬停验证", "请切回游戏   ·   F12 / Esc 取消")
                self.app.status.set(f"{seconds} 秒后验证圆盘，请切回游戏。仅移动鼠标，不会扫弦。")
            return
        if self.index == 6:
            self._end("悬停验证已结束。若 6 个扇区都依次高亮，请保存校准。" if self.draft
                      else "悬停验证已结束。若有偏差，可单独重录对应扇区。")
            return
        hwnd = self._check_window()
        if self.index == 0:
            ui.check_privilege(hwnd, self.app.privileges.elevated, self.app.log)
            if not self.rect:
                self.app.log("无法读取客户区，使用绝对坐标验证。")
        # 验证路径只移动鼠标，不创建播放发送器，不点击、不翻页。
        x, y = self._six_slots(self.rect)[self.index]
        ga.set_cursor(x, y)
        name = ga.WHEEL_ORDER[self.index]
        self.index += 1
        self.overlay.show(f"悬停验证  {self.index} / 6    ·    {name}", "不点击、不扫弦   ·   F12 / Esc 取消")
        self.next_move = time.perf_counter() + 0.4

    def _tick(self):
        self.timer = None
        try:
            held = pressed_keys()
            new, self.held = held - self.held, held
            if "cancel" in held:
                self.cancel()
            elif self.operation == "verify":
                self._verify_step()
            elif "undo" in new:
                if self.points:
                    self.points.pop()
                if not self.points:
                    self.target = self.rect = None
                self._prompt()
            elif "record" in new:
                self._capture()
        except ui.ElevationRequired as exc:
            self._end(str(exc))
            self.app.privileges.prompt()
        except (OSError, ValueError, RuntimeError, tk.TclError) as exc:
            self._end(f"圆盘操作已停止。{exc}")
        if self.active:
            self.timer = self.after(15, self._tick)
