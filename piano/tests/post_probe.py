# -*- coding: utf-8 -*-
"""验证 PostMessage 兼容模式的消息格式能把按键送到窗口（用的是自己的 Tk 窗口）。

运行：python tests/post_probe.py
结果仅作参考：Tk 对“未聚焦窗口的 WM_KEYDOWN”处理方式可能不同，
没有事件不代表 PostMessage 无效；游戏里是否有效以实际试弹为准。
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import tkinter as tk  # noqa: E402

import piano_auto as pa  # noqa: E402

title = f"piano-post-probe-{os.getpid()}"
root = tk.Tk()
root.title(title)
root.geometry("300x100+120+120")
events = []
root.bind("<KeyPress>", lambda e: events.append(("down", e.keysym)))
root.bind("<KeyRelease>", lambda e: events.append(("up", e.keysym)))
root.update()

hwnd = pa.find_window(title)
print("hwnd:", hwnd)
if not hwnd or pa.window_pid(hwnd) != os.getpid():
    print("SKIP: 找不到本进程的测试窗口")
    root.destroy()
    sys.exit(0)

sender = pa.Sender(mode="post", hwnd=hwnd)
sender.key_down("A")
root.update()
time.sleep(0.05)
sender.key_up("A")
root.update()
time.sleep(0.05)
root.update()
sender.release_all()
root.destroy()

print("events:", events)
print("PostMessage 模式 OK" if events else "SKIP: Tk 未收到窗口消息，无法确认兼容模式")
