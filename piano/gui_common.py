# -*- coding: utf-8 -*-
"""钢琴与吉他共用的窗口保护、权限、曲谱列表和播放进度控件。"""

import ctypes
from ctypes import wintypes as wt
import os
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

if __package__:
    from . import piano_auto as pa
else:
    import piano_auto as pa


ERROR_CANCELLED = 1223
RESTART_LABEL = "以管理员身份重启（UAC）"


class _MonitorInfo(ctypes.Structure):
    _fields_ = (("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT), ("dwFlags", wt.DWORD))


def work_area(root):
    """取窗口所在显示器的可用工作区，排除任务栏，保留副屏的负坐标。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        monitor = user32.MonitorFromWindow
        monitor.argtypes = (wt.HWND, wt.DWORD)
        monitor.restype = wt.HMONITOR
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        get_info = user32.GetMonitorInfoW
        get_info.argtypes = (wt.HMONITOR, ctypes.POINTER(_MonitorInfo))
        get_info.restype = wt.BOOL
        handle = monitor(root.winfo_id(), 2)  # MONITOR_DEFAULTTONEAREST
        if handle and get_info(handle, ctypes.byref(info)):
            r = info.rcWork
            if r.right > r.left and r.bottom > r.top:
                return r.left, r.top, r.right - r.left, r.bottom - r.top
    except (AttributeError, OSError, ctypes.ArgumentError, tk.TclError):
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def enable_tk_scaling(root):
    """在创建控件前设置 Tk 字号和窗口上限，为边框和标题栏留出空间。"""
    dpi = 96
    try:
        get_dpi = ctypes.windll.user32.GetDpiForWindow
        get_dpi.argtypes = (wt.HWND,)
        get_dpi.restype = wt.UINT
        current = get_dpi(root.winfo_id())
        if current:
            dpi = current
            root.tk.call("tk", "scaling", dpi / 72.0)
    except (AttributeError, OSError, ctypes.ArgumentError, tk.TclError):
        pass
    area = work_area(root)
    root.maxsize(max(1, area[2] - round(16 * dpi / 96)),
                 max(1, area[3] - round(48 * dpi / 96)))
    return area


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = (("cbSize", wt.DWORD), ("fMask", wt.ULONG), ("hwnd", wt.HWND),
                ("lpVerb", wt.LPCWSTR), ("lpFile", wt.LPCWSTR), ("lpParameters", wt.LPCWSTR),
                ("lpDirectory", wt.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wt.HINSTANCE),
                ("lpIDList", wt.LPVOID), ("lpClass", wt.LPCWSTR), ("hkeyClass", wt.HKEY),
                ("dwHotKey", wt.DWORD), ("hIcon", wt.HANDLE), ("hProcess", wt.HANDLE))


def relaunch_as_admin(instrument, hwnd=None):
    """仅带乐器选项重新启动。UAC 取消返回 False，其他失败保留当前窗口并报告原因。"""
    if instrument not in ("piano", "guitar"):
        raise ValueError("请选择钢琴或吉他。")
    folder = os.path.abspath(pa.app_root())
    args = ["--" + instrument]
    if not getattr(sys, "frozen", False):
        args.insert(0, os.path.join(folder, "launcher.py"))
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x100 | 0x400  # SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI（错误由本窗口处理）
    info.hwnd = hwnd
    info.lpVerb = "runas"
    info.lpFile = sys.executable
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = folder
    info.nShow = 1  # SW_SHOWNORMAL
    execute = ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW
    execute.argtypes = (ctypes.POINTER(_ShellExecuteInfo),)
    execute.restype = wt.BOOL
    ctypes.set_last_error(0)
    if execute(ctypes.byref(info)):
        return True
    error = ctypes.get_last_error()
    if error == ERROR_CANCELLED:
        return False
    raise ctypes.WinError(error)


def current_elevation():
    return pa.is_elevated(os.getpid())


def window_elevation(hwnd):
    try:
        return pa.is_elevated(pa.window_pid(hwnd)) if hwnd else None
    except (OSError, ctypes.ArgumentError):
        return None


class ElevationRequired(RuntimeError):
    """交给 Tk 主线程询问用户，工作线程不得直接请求 UAC。"""


def check_privilege(hwnd, own, log):
    target = window_elevation(hwnd)
    if own is False and target is True:
        raise ElevationRequired("游戏权限高于工具。Windows UIPI 可能阻止输入，已暂停演奏。")
    if target is None or own is None:
        log(f"权限无法确认（工具：{pa.privilege_label(own)}，目标：{pa.privilege_label(target)}）。"
            "未自动提权，若无响应请检查游戏权限。")


class PrivilegeBar:
    def __init__(self, parent, instrument, log, close):
        self.root = parent.winfo_toplevel()
        self.instrument = instrument
        self.log = log
        self.close = close
        self.elevated = current_elevation()
        self.busy = False
        self.row = ttk.Frame(parent)
        ttk.Label(self.row, text=f"当前权限  ·  {pa.privilege_label(self.elevated)}").pack(side="left")
        self.button = ttk.Button(self.row, text="已是管理员" if self.elevated else RESTART_LABEL,
                                 command=self.restart)
        self.button.pack(side="right")
        self.set_busy(False)

    def set_busy(self, busy):
        self.busy = busy
        self.button.configure(state="disabled" if busy or self.elevated else "normal")

    def restart(self):
        if self.elevated or self.busy:
            return
        try:
            if relaunch_as_admin(self.instrument, self.root.winfo_id()):
                self.close()
            else:
                self.log("已取消 UAC，当前窗口保持打开。未发送演奏输入。")
        except (OSError, ValueError) as exc:
            messagebox.showerror("重启失败", f"当前窗口保持打开。\n{exc}", parent=self.root)

    def prompt(self):
        if messagebox.askyesno(
                "游戏权限更高，已暂停演奏",
                "游戏以管理员身份运行，工具当前为普通用户。Windows 的用户界面权限隔离（UIPI）"
                "可能阻止键鼠输入。本轮已停止。\n\n"
                f"确认来源可信且需要提升权限后，是否选择「{RESTART_LABEL}」？\n"
                "重启后不会自动演奏，请重新选择窗口并手动开始。选择「否」可保留当前窗口。",
                parent=self.root, icon="warning", default="no"):
            self.restart()


def score_choices(here, recent, bundled, extensions=(".txt", ".mid", ".midi")):
    """保留最近使用顺序，按实际路径合并绝对路径和内置相对路径。"""
    items, seen = [], set()
    for path in recent + bundled:
        if not path.lower().endswith(extensions):
            continue
        full = os.path.abspath(os.path.join(here, path))
        key = os.path.normcase(full)
        if key not in seen and os.path.isfile(full):
            seen.add(key)
            items.append(path)
    return items


def initial_score(here, items, sample):
    """首次打开时优先选内置示例，保留历史列表顺序和实际路径写法。"""
    target = os.path.normcase(os.path.abspath(os.path.join(here, sample)))
    for item in items:
        if os.path.normcase(os.path.abspath(os.path.join(here, item))) == target:
            return item
    return items[0] if items else ""


def check_playback_window(keyword):
    """在同一个窗口句柄上检查进程和标题，避免向工具自身发送演奏输入。"""
    hwnd = pa.foreground_hwnd()
    pid = pa.window_pid(hwnd) if hwnd else 0
    if not pid or pid == os.getpid():
        raise RuntimeError("请先将游戏切到前台，演奏已停止。")
    if keyword and keyword.casefold() not in pa._win_title(hwnd).casefold():
        raise RuntimeError("前台窗口不匹配，演奏已停止。")
    return hwnd


def foreground_guard(keyword, target):
    """目标来自倒计时结束时的同一次核验。即使标题相同也不跟随其他窗口。"""
    def guard():
        if check_playback_window(keyword) != target:
            raise RuntimeError("前台窗口已切换，演奏已停止。")
    return guard


def progress_row(parent, content, status):
    # 优先分配状态和进度所需的空间，缩小窗口时先压缩日志区。
    ttk.Label(parent, textvariable=status, anchor="w", padding=(12, 4)).pack(
        side="bottom", fill="x", before=content)
    row = ttk.Frame(parent)
    row.pack(side="bottom", fill="x", padx=12, pady=(4, 0), before=content)
    bar = ttk.Progressbar(row, mode="determinate", maximum=100)
    bar.pack(side="left", fill="x", expand=True)
    label = ttk.Label(row, text="00:00 / 00:00", anchor="e")
    label.pack(side="right", padx=(10, 0))
    return bar, label


def fit_controls(root, logbox, width, height):
    """按当前 DPI 和字体保留控件宽度，最小高度允许缩短日志区。"""
    root.update_idletasks()
    width = max(width, root.winfo_reqwidth())
    height = max(height, root.winfo_reqheight() - logbox.winfo_reqheight() // 2)
    max_width, max_height = root.maxsize()
    root.minsize(min(width, max_width), min(height, max_height))


def set_progress(bar, label, elapsed, total):
    """仅在 Tk 主线程调用。停止时允许把两项一起清零。"""
    total = max(0.0, total)
    elapsed = min(total, max(0.0, elapsed))
    bar.configure(value=100.0 * (elapsed / total) if total else 0.0)
    label.configure(text=f"{pa.format_duration(elapsed)} / {pa.format_duration(total)}")
