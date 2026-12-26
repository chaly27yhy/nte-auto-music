# -*- coding: utf-8 -*-
"""吉他版一键自测：逻辑自测 → 示范谱 dry-run → 鼠标链路 → 坏谱报错。"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def run(label, args):
    print(f"\n===== {label} =====", flush=True)
    p = subprocess.run([PY] + args, cwd=ROOT, env=ENV,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="replace")
    print(p.stdout.strip())
    if p.returncode != 0:
        print(f"[FAIL] {label} 退出码 {p.returncode}")
        sys.exit(1)
    if not p.stdout.startswith("SKIP:"):
        print(f"[OK] {label}")


def main():
    # 子进程以 UTF-8 输出，避免重定向时按系统代码页重新编码。
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    run("内置逻辑自测", [os.path.join(ROOT, "guitar_auto.py"), "--self-test"])
    run("示范谱 dry-run", [os.path.join(ROOT, "guitar_auto.py"),
                         os.path.join("songs", "example.txt"), "--dry-run"])
    # 鼠标链路：受限环境（沙箱/远程）里会打印 SKIP 并返回 0
    run("鼠标注入链路", [os.path.join(HERE, "test_mouse.py")])

    # 钢琴键模式（键盘）
    run("键位模式自测", [os.path.join(ROOT, "guitar_keys.py"), "--self-test"])
    run("键位模式 dry-run", [os.path.join(ROOT, "guitar_keys.py"),
                           os.path.join("..", "piano", "scores", "twinkle.txt"), "--dry-run"])
    run("键位离线测试", [os.path.join(HERE, "test_keys.py")])

    # 和弦/品格页面
    run("页面模式测试", [os.path.join(HERE, "test_pages.py")])
    run("跨页调度、按键冲突和 MIDI 边界", [os.path.join(HERE, "test_wheel.py")])
    run("圆盘校准、相对坐标和仅悬停验证", [os.path.join(HERE, "test_calibration.py")])
    run("品格谱 dry-run", [os.path.join(ROOT, "guitar_auto.py"),
                         os.path.join("songs", "fret_example.txt"), "--dry-run"])
    run("第2页和弦谱 dry-run", [os.path.join(ROOT, "guitar_auto.py"),
                             os.path.join("songs", "page2_example.txt"), "--dry-run"])

    # MIDI → 圆盘和弦（自动配和弦）
    run("MIDI 自动配和弦测试", [os.path.join(HERE, "test_midi_chords.py")])
    run("MIDI 配和弦 dry-run", [os.path.join(ROOT, "guitar_auto.py"),
                             os.path.join("tests", "chord_prog.mid"), "--dry-run"])

    # 图形界面（隐藏窗口，不进入 mainloop）
    run("图形界面冒烟测试", [os.path.join(HERE, "test_gui.py")])

    print("\n===== 坏谱子应报错 =====", flush=True)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        bad = os.path.join(tmp, "invalid.txt")
        with open(bad, "w", encoding="utf-8") as dst:
            dst.write("tempo 90\nG\n")
        p = subprocess.run([PY, os.path.join(ROOT, "guitar_auto.py"), bad, "--dry-run"],
                           cwd=ROOT, env=ENV, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        print(p.stdout.strip())
    if p.returncode == 0 or "格式应为" not in (p.stdout or ""):
        print("[FAIL] 坏谱子没有按预期报错")
        sys.exit(1)
    print("[OK] 坏谱子正确报错")

    print("\n[OK] 全部自测通过")


if __name__ == "__main__":
    main()
