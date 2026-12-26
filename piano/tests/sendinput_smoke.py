# -*- coding: utf-8 -*-
"""在测试窗口内验证普通键和 Shift 组合键的按下、抬起事件。"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from input_desktop import input_window, require_desktop, require_target
import piano_auto as pa


def main():
    u = require_desktop()
    events = []
    with input_window(u, "SendInput · 窗口事件测试") as root:
        root.bind("<KeyPress>", lambda e: events.append(("down", e.keysym)))
        root.bind("<KeyRelease>", lambda e: events.append(("up", e.keysym)))
        sender = pa.Sender()
        try:
            for key, modifier in (("A", None), ("S", "shift")):
                require_target(u, root)
                sender.mod_on(modifier)
                sender.key_down(key)
                root.update()
                time.sleep(0.03)
                sender.key_up(key)
                sender.mod_off(modifier)
                time.sleep(0.05)
                root.update()
        finally:
            sender.release_all()
        require_target(u, root)
    for kind in ("down", "up"):
        for key in ("a", "s"):
            assert any(k == kind and v.lower() == key for k, v in events), (kind, key, events)
    assert any(k == "down" and v.startswith("Shift") for k, v in events), events
    print("SendInput smoke OK")


if __name__ == "__main__":
    main()
