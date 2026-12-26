# -*- coding: utf-8 -*-
"""仅在交互桌面专用窗口内验证光标移动与左右键，退出时还原光标。"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "piano", "tests"))

from input_desktop import input_window, require_desktop, require_target, skip


def main():
    u = require_desktop()
    import guitar_auto as g

    with input_window(u, "吉他 · 鼠标输入测试") as root:
        try:
            origin = g.cursor_pos()
        except OSError as exc:
            skip(f"当前桌面不能读取光标（{exc}）")
        center = (root.winfo_rootx() + root.winfo_width() // 2,
                  root.winfo_rooty() + root.winfo_height() // 2)
        require_target(u, root, center)
        try:
            try:
                g.set_cursor(*center)
            except (OSError, RuntimeError) as exc:
                skip(f"当前桌面不能移动光标（{exc}）")
            time.sleep(0.05)
            if any(abs(a - b) > 2 for a, b in zip(g.cursor_pos(), center)):
                skip("光标已偏离测试区域")
            print("光标移动 OK")
            for name, vk, down, up in (
                    ("左键", 1, g.MOUSEEVENTF_LEFTDOWN, g.MOUSEEVENTF_LEFTUP),
                    ("右键", 2, g.MOUSEEVENTF_RIGHTDOWN, g.MOUSEEVENTF_RIGHTUP)):
                root.update()
                require_target(u, root, g.cursor_pos())
                g.send_mouse(down)
                try:
                    time.sleep(0.05)
                    assert u.GetAsyncKeyState(vk) & 0x8000, f"{name}未按下"
                finally:
                    g.send_mouse(up)
                time.sleep(0.05)
                assert not u.GetAsyncKeyState(vk) & 0x8000, f"{name}未抬起"
                print(f"{name}按下/抬起 OK")
        finally:
            try:
                g.set_cursor(*origin)
            except (OSError, RuntimeError) as exc:
                print(f"无法还原光标：{exc}")
    print("鼠标输入测试通过")


if __name__ == "__main__":
    main()
