# -*- coding: utf-8 -*-
"""依次检查解析器、键位、简谱、GUI 和输入事件。

运行：python tests/run_all.py
SendInput 测试仅在专用窗口内运行。
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

env = dict(os.environ)
env["PYTHONIOENCODING"] = "utf-8"
env["PYTHONDONTWRITEBYTECODE"] = "1"

STEPS = [
    ("生成测试 MIDI", os.path.join(HERE, "gen_midis.py")),
    ("解析器 / 键位 / 简谱断言", os.path.join(HERE, "check.py")),
    ("升降号、同键冲突、调度及前台保护", os.path.join(HERE, "test_playback.py")),
    ("GUI 冒烟", os.path.join(HERE, "gui_smoke.py")),
    ("SendInput 按键状态", os.path.join(HERE, "sendinput_state.py")),
    ("SendInput 窗口事件", os.path.join(HERE, "sendinput_smoke.py")),
    ("PostMessage 兼容模式验证", os.path.join(HERE, "post_probe.py")),
]


def main():
    # PowerShell 重定向时可能使用系统代码页，与子进程统一为 UTF-8。
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    for title, path in STEPS:
        print(f"\n=== {title} ===", flush=True)
        rc = subprocess.call([sys.executable, path], cwd=ROOT, env=env)
        if rc != 0:
            print(f"\n失败：{os.path.basename(path)} 返回 {rc}")
            return rc
    print("\n[OK] 全部自测通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
