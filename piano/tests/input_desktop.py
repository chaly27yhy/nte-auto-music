# -*- coding: utf-8 -*-
"""仅允许实际输入测试在交互桌面的专用 Tk 窗口中运行。"""

import ctypes
from ctypes import wintypes as wt
import os
import sys
import time
from contextlib import contextmanager


def skip(reason):
    print(f"SKIP: {reason}")
    raise SystemExit(0)


def require_desktop():
    """先检查 CI，服务桌面或锁屏时不创建窗口、不发送任何输入。"""
    if os.environ.get("CI", "").strip().lower() in ("1", "true", "yes", "on"):
        skip("CI 环境禁用真实键鼠输入")
    if sys.platform != "win32":
        skip("输入测试需要 Windows 交互桌面")
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentThreadId.restype = wt.DWORD
        u.GetThreadDesktop.argtypes = (wt.DWORD,)
        u.GetThreadDesktop.restype = wt.HANDLE
        u.GetUserObjectInformationW.argtypes = (
            wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD))
        u.GetForegroundWindow.restype = wt.HWND
        u.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
        u.WindowFromPoint.argtypes = (wt.POINT,)
        u.WindowFromPoint.restype = wt.HWND
        u.GetAsyncKeyState.restype = ctypes.c_short
        desktop = u.GetThreadDesktop(k.GetCurrentThreadId())
        active = wt.BOOL()
        # UOI_IO = 6，查询当前线程所属桌面是否正在接收输入。
        if not desktop or not u.GetUserObjectInformationW(
                desktop, 6, ctypes.byref(active), ctypes.sizeof(active), None):
            skip("无法确认输入桌面")
        if not active.value or not u.GetForegroundWindow():
            skip("当前桌面未接收输入")
        if any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (1, 2, 16, 17, 18, 65, 83, 91, 92)):
            skip("检测到按键或鼠标正在使用")
        return u
    except (AttributeError, OSError) as exc:
        skip(f"桌面不可用（{exc}）")


def require_target(u, root, point=None):
    """发送前复查前台窗口和鼠标落点都属于本测试进程。"""
    def owned(hwnd):
        pid = wt.DWORD()
        return hwnd and u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) and pid.value == os.getpid()

    if not owned(u.GetForegroundWindow()) or root.focus_get() is None:
        skip("测试窗口未获得或已失去焦点")
    if point is not None and not owned(u.WindowFromPoint(wt.POINT(*point))):
        skip("鼠标落点不在测试窗口内")


@contextmanager
def input_window(u, title):
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        skip(f"无法创建交互窗口（{exc}）")
    try:
        root.title(title)
        root.geometry("320x140+80+80")
        root.attributes("-topmost", True)
        root.update()
        root.focus_force()
        root.update()
        time.sleep(0.15)
        root.update()
        require_target(u, root)
        yield root
    finally:
        root.destroy()
