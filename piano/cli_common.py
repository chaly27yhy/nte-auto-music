"""启动器及独立命令行入口共用的输出、参数和倒计时处理。"""

import math
import sys


def configure_utf8():
    """仅在入口设置编码，兼容无控制台的 EXE 和测试替换的文本流。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass  # 流已关闭或不支持修改编码。


def checked_number(value, label, *, allow_zero=False):
    """入口和调度器共用，拒绝可通过普通大小比较的 NaN、无穷及溢出。"""
    try:
        valid = math.isfinite(value) and (value >= 0 if allow_zero else value > 0)
    except (TypeError, OverflowError):
        valid = False
    if not valid:
        condition = "非负" if allow_zero else "大于 0 的"
        raise ValueError(f"{label}必须是{condition}有限数值。")
    return value


def parse_playback_args(parser, argv):
    args = parser.parse_args(argv)
    if args.dry_run:
        # 在任何测试、校准或设备初始化之前拒绝冲突。仍允许离线导出 --to-sheet。
        for name in ("self_test", "click_test", "key_test", "calibrate"):
            if getattr(args, name, None) not in (None, False):
                flag = "--" + name.replace("_", "-")
                parser.error(f"--dry-run 仅用于离线预览，不能与 {flag} 同时使用。")
    for name in ("speed", "hold", "click_hold", "humanize", "countdown", "limit",
                 "probe", "hover", "switch_lead", "max_notes"):
        value = getattr(args, name, None)
        if value is not None:
            try:
                checked_number(value, "--" + name.replace("_", "-"),
                               allow_zero=name not in ("speed", "hold", "click_hold"))
            except ValueError as exc:
                parser.error(str(exc))
    if getattr(args, "window", None) is not None:
        args.window = args.window.strip()
        if not args.window:
            parser.error("--window 需要非空窗口标题。")
    return args


def countdown(seconds, stop_evt, beep=None):
    checked_number(seconds, "倒计时", allow_zero=True)
    for i in range(math.ceil(seconds), 0, -1):
        if stop_evt.is_set():
            return False
        print(i, end=" ", flush=True)
        if beep:
            beep(440, 60)
        if stop_evt.wait(min(1, seconds - (i - 1))):
            return False
    print()
    return not stop_evt.is_set()
