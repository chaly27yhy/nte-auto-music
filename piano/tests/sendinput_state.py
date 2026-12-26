# -*- coding: utf-8 -*-
"""使用 GetAsyncKeyState 验证 SendInput，输入限定在测试窗口内。"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from input_desktop import input_window, require_desktop, require_target
import piano_auto as pa


def main():
    u = require_desktop()

    def is_down(vk):
        return bool(u.GetAsyncKeyState(vk) & 0x8000)

    with input_window(u, "SendInput · 按键状态测试") as root:
        sender = pa.Sender()
        try:
            require_target(u, root)
            sender.key_down("A")
            time.sleep(0.03)
            assert is_down(0x41), "A down"
            sender.key_up("A")
            time.sleep(0.03)
            assert not is_down(0x41), "A up"

            require_target(u, root)
            sender.mod_on("shift")
            time.sleep(0.03)
            assert is_down(0x10), "Shift down"
            require_target(u, root)
            sender.key_down("S")
            time.sleep(0.03)
            assert is_down(0x53), "S down (with Shift)"
            sender.key_up("S")
            sender.mod_off("shift")
            time.sleep(0.03)
            assert not is_down(0x53) and not is_down(0x10), "S / Shift up"
        finally:
            sender.release_all()
    print("SendInput state OK")


if __name__ == "__main__":
    main()
