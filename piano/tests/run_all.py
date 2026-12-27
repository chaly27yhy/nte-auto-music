# -*- coding: utf-8 -*-
"""依次检查解析器、键位、简谱、GUI 和输入事件。

运行：python tests/run_all.py
SendInput 测试仅在专用窗口内运行。
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

env = dict(os.environ)
env["PYTHONIOENCODING"] = "utf-8"
env["PYTHONDONTWRITEBYTECODE"] = "1"

STEPS = [
    ("临时生成并核对 5 个 MIDI 样本", os.path.join(HERE, "gen_midis.py")),
    ("解析器 / 键位 / 简谱断言", os.path.join(HERE, "check.py")),
    ("升降号、同键冲突、调度及前台保护", os.path.join(HERE, "test_playback.py")),
    ("GUI 冒烟", os.path.join(HERE, "gui_smoke.py")),
    ("SendInput 按键状态", os.path.join(HERE, "sendinput_state.py")),
    ("SendInput 窗口事件", os.path.join(HERE, "sendinput_smoke.py")),
    ("PostMessage 兼容模式验证", os.path.join(HERE, "post_probe.py")),
]


def run_step(path):
    command = [sys.executable, path]
    with tempfile.TemporaryDirectory(prefix="piano-test-") as folder:
        generate = os.path.basename(path) == "gen_midis.py"
        if generate:
            command.extend(["--output-dir", folder])
        result = subprocess.run(command, cwd=ROOT, env=dict(env, LOCALAPPDATA=folder), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        print(result.stdout, end="")
        if result.returncode:
            print(f"{os.path.basename(path)} 退出码 {result.returncode}")
            return "FAIL"
        if generate:
            names = {"basic.mid", "hanging.mid", "mixed_events.mid", "tempo_running.mid", "tempo_track.mid"}
            if {p.name for p in Path(folder).glob("*.mid")} != names:
                print("生成的 MIDI 样本清单不匹配。")
                return "FAIL"
            for name in sorted(names):
                if Path(folder, name).read_bytes() != Path(HERE, name).read_bytes():
                    print(f"MIDI 样本内容不一致：{name}")
                    return "FAIL"
        if any(line.startswith("SKIP:") for line in result.stdout.splitlines()):
            return "SKIP"
        return "OK"


def main():
    # PowerShell 重定向时可能使用系统代码页，与子进程统一为 UTF-8。
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    counts = {"OK": 0, "FAIL": 0, "SKIP": 0}
    for title, path in STEPS:
        print(f"\n=== {title} ===", flush=True)
        try:
            status = run_step(path)
        except OSError as exc:
            print(exc)
            status = "FAIL"
        counts[status] += 1
        print(f"[{status}] {title}")
    print(f"\n钢琴测试共 {len(STEPS)} 组：通过 {counts['OK']}，失败 {counts['FAIL']}，跳过 {counts['SKIP']}")
    return int(bool(counts["FAIL"]))


if __name__ == "__main__":
    sys.exit(main())
