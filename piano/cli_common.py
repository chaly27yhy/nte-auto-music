"""启动器及独立命令行入口共用的输出、参数和倒计时处理。"""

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


def parse_playback_args(parser, argv):
    args = parser.parse_args(argv)
    if args.dry_run:
        # 在任何测试、校准或设备初始化之前拒绝冲突。仍允许离线导出 --to-sheet。
        for name in ("self_test", "click_test", "key_test", "calibrate"):
            if getattr(args, name, None) not in (None, False):
                flag = "--" + name.replace("_", "-")
                parser.error(f"--dry-run 仅用于离线预览，不能与 {flag} 同时使用。")
    return args


def countdown(seconds, stop_evt, beep=None):
    for i in range(int(seconds), 0, -1):
        if stop_evt.is_set():
            return False
        print(i, end=" ", flush=True)
        if beep:
            beep(440, 60)
        if stop_evt.wait(1):
            return False
    print()
    return not stop_evt.is_set()
