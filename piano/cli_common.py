"""启动器及独立命令行入口共用的输出、参数和倒计时处理。"""

import argparse
import math
import sys

MIN_HOLD = 0.05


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


def checked_hold(value, label="按键时长"):
    if checked_number(value, label) < MIN_HOLD:
        raise ValueError(f"{label}不能短于 {MIN_HOLD} 秒。")
    return value


def parse_playback_args(parser, argv):
    # 批处理只提供默认谱子，保留用户的完整参数列表交给 argparse 解析。
    parser.add_argument("--default-song", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.song:
        args.song = args.default_song
    tests = ("self_test", "click_test", "key_test")
    if args.dry_run:
        # 在任何测试、校准或设备初始化之前拒绝冲突。仍允许离线导出 --to-sheet。
        for name in (*tests, "calibrate"):
            if getattr(args, name, None) not in (None, False):
                flag = "--" + name.replace("_", "-")
                parser.error(f"--dry-run 仅用于离线预览，不能与 {flag} 同时使用。")
    if hasattr(args, "hold"):
        try:
            checked_hold(args.hold, "--hold")
        except ValueError as exc:
            parser.error(str(exc))
    for name in ("speed", "click_hold", "humanize", "countdown", "limit",
                 "probe", "hover", "switch_lead", "max_notes"):
        value = getattr(args, name, None)
        if value is not None:
            try:
                checked_number(value, "--" + name.replace("_", "-"),
                               allow_zero=name not in ("speed", "click_hold"))
            except ValueError as exc:
                parser.error(str(exc))
    if getattr(args, "window", None) is not None:
        args.window = args.window.strip()
        if not args.window:
            parser.error("--window 需要非空窗口标题。")
    testing = any(getattr(args, name, None) not in (None, False) for name in tests)
    offline = (args.dry_run or getattr(args, "probe", None) is not None
               or getattr(args, "mapping", None) not in (None, False)
               or getattr(args, "calibrate", None))
    if testing or (args.song and not offline):
        if getattr(args, "ignore_focus", False):
            print("风险警告：--ignore-focus 已关闭标题匹配和窗口锁定，键鼠输入可能误发给其他窗口！"
                  "请保持游戏在前台，按 F12 可停止。", flush=True)
        elif not args.window:
            parser.error('实弹和测试需要 --window "游戏窗口标题"。仅预览曲谱可用 --dry-run；'
                         '确需放弃窗口保护时显式传入 --ignore-focus（有误操作风险）。')
    return args


def playback_target(args):
    """倒计时后只绑定已核验的前台句柄。CLI 不自动触发 UAC。"""
    if __package__:
        from . import gui_common as ui
    else:
        import gui_common as ui

    keyword = None if args.ignore_focus else (args.window or "").strip()
    if keyword == "":
        raise RuntimeError("请用 --window 指定游戏窗口，或显式传入 --ignore-focus。")
    target = ui.check_playback_window(keyword)
    try:
        ui.check_privilege(target, ui.current_elevation(), print)
    except ui.ElevationRequired as exc:
        raise RuntimeError(f"{exc} 请检查游戏权限，或在图形界面确认后选择「{ui.RESTART_LABEL}」。") from exc
    if args.ignore_focus:
        # 与吉他 GUI 一样，即使关闭标题限制也禁止向工具自身或无效窗口输入。
        def guard():
            ui.check_playback_window(None)
    else:
        guard = ui.foreground_guard(keyword, target)
    guard()
    return target, guard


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
