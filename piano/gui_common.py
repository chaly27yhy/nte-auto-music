# -*- coding: utf-8 -*-
"""钢琴与吉他共用的曲谱列表和播放进度控件。"""

import os
from tkinter import ttk

import piano_auto as pa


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
    root.minsize(min(width, root.winfo_screenwidth() - 32),
                 min(height, root.winfo_screenheight() - 96))


def set_progress(bar, label, elapsed, total):
    """仅在 Tk 主线程调用。停止时允许把两项一起清零。"""
    total = max(0.0, total)
    elapsed = min(total, max(0.0, elapsed))
    bar.configure(value=100.0 * (elapsed / total) if total else 0.0)
    label.configure(text=f"{pa.format_duration(elapsed)} / {pa.format_duration(total)}")
