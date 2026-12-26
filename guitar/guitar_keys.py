# -*- coding: utf-8 -*-
"""《异环》吉他自动弹奏（钢琴键模式）。

游戏中的「钢琴键模式」提供三排共 36 个音：
  高音  E5 … D#6   按键 1 2 3 4 5 6 7 8 9 0 - =
  中音  E4 … D#5   按键 Q W E R T Y U I O P [ ]
  低音  E3 … D#4   按键 A S D F G H J K L ; ' Enter

E3~D#6 的 36 个半音各有独立按键，无需 Shift/Ctrl。程序读取 MIDI 或简谱，
按时间轴模拟按键。

用法：
  python guitar_keys.py --mapping                  # 看键位表
  python guitar_keys.py --self-test                # 逻辑自测
  python guitar_keys.py 曲子.mid --dry-run          # 看时间轴
  python guitar_keys.py 曲子.mid                    # 实际演奏（倒计时内切回游戏，F12 急停）
  python guitar_keys.py 曲子.mid --window 异环      # 前台不是异环就不弹

注意：必须在游戏里先切到「钢琴键模式」（左边菜单那个按钮），和弦圆盘模式用
guitar_auto.py。
"""

import argparse
import ctypes
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "piano"))
import piano_auto as pa  # noqa: E402  复用 MIDI/简谱解析、播放循环、F12 急停

# 三排键位，从低到高；每排 12 个半音，构成 E 起始的 36 个音
# 低音行最后一个键是 Enter，程序里用 "\r" 表示
ROWS = (
    "ASDFGHJKL;'\r",  # 低音 E3 ~ D#4
    "QWERTYUIOP[]",   # 中音 E4 ~ D#5
    "1234567890-=",   # 高音 E5 ~ D#6
)
ROW_NAMES = ("低音 E3~D#4", "中音 E4~D#5", "高音 E5~D#6")
BASE = 40   # E3
SPAN = 36   # E3..D#6

# 非字母键的虚拟键码（美式布局）
EXTRA_VK = {
    **{str(d): 0x30 + d for d in range(10)},
    "-": 0xBD, "=": 0xBB,
    "[": 0xDB, "]": 0xDD,
    ";": 0xBA, "'": 0xDE,
    ",": 0xBC, ".": 0xBE, "/": 0xBF,
    "\r": 0x0D,  # Enter
}


def key_label(key):
    """按键在界面上的显示名（Enter 不是可见字符）。"""
    return "Enter" if key == "\r" else key



def fit_range(midi):
    """超出 E3~D#6 的音按八度折叠回来。"""
    while midi < BASE:
        midi += 12
    while midi > BASE + SPAN - 1:
        midi -= 12
    return midi


NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_label(midi):
    """按游戏界面上的写法：MIDI 48 = C4，MIDI 40 = E3。"""
    return f"{NAMES[midi % 12]}{midi // 12}"


def key_for(midi):
    rel = fit_range(midi) - BASE
    row, idx = divmod(rel, 12)
    return ROWS[row][idx]


class Sender(pa.Sender):
    """在钢琴版 Sender 的基础上补上数字和标点键。"""

    def __init__(self, scancode=True, mode="sendinput", hwnd=0):
        super().__init__(scancode=scancode, mode=mode, hwnd=hwnd)
        for ch, vk in EXTRA_VK.items():
            self.codes[ch] = (vk, self.user32.MapVirtualKeyW(vk, 0) & 0xFF)


def build_actions(timeline, hold=0.12, sustain=False):
    """[(开始, 时长, 音高)] -> [(时间, 顺序, 按下/抬起, 键, None)]"""
    by_key = {}
    for t, dur, midi in timeline:
        letter = key_for(midi)
        down = max(0.0, t)
        length = min(max(dur, 0.05), 4.0) if sustain else hold
        by_key.setdefault(letter, []).append([down, down + max(length, 0.05)])

    acts = []
    for letter, notes in by_key.items():
        notes.sort()
        # 同一个键还没抬起又要按下：把前一次松开提前，否则游戏收不到新的按下
        for i in range(len(notes) - 1):
            if notes[i + 1][0] < notes[i][1]:
                notes[i][1] = max(notes[i][0], notes[i + 1][0] - 0.001)
        for down, up in notes:
            acts.append([down, 1, "down", letter, None])
            acts.append([up, 0, "up", letter, None])

    acts.sort(key=lambda a: (a[0], a[1]))
    return [tuple(a) for a in acts]


def print_mapping():
    print(f"可用音域：{note_label(BASE)} ~ {note_label(BASE + SPAN - 1)}"
          f"（{SPAN} 个半音，超出部分按八度折叠）\n")
    for row, name in enumerate(ROW_NAMES):
        cells = []
        for idx in range(12):
            midi = BASE + row * 12 + idx
            cells.append(f"{note_label(midi)}={key_label(ROWS[row][idx])}")
        print(f"{name}  " + "  ".join(cells))
    print("\n注意：标点键按美式键盘布局；低音行最后一个是 Enter。"
          "如果对不上，先跑 --self-test 再用游戏里音阶确认一下。")


def show(timeline, limit=40):
    total = max(t + d for t, d, m in timeline)
    print(f"\n时间轴（前 {min(limit, len(timeline))} 个，共 {len(timeline)} 个，总长 {total:.2f}s）")
    for t, d, m in timeline[:limit]:
        f = fit_range(m)
        tag = "" if f == m else "  (八度折叠)"
        print(f"  {t:8.3f}s  {note_label(f):<4} 时长{d:5.2f}s → {key_label(key_for(f))}{tag}")
    if len(timeline) > limit:
        print(f"  …… 后面还有 {len(timeline) - limit} 个音符")


def self_test():
    keys = [key_for(BASE + i) for i in range(SPAN)]
    assert len(set(keys)) == SPAN, "36 个音的按键有重复"
    assert keys[0] == "A" and keys[11] == "\r", keys[:12]
    assert keys[12] == "Q" and keys[23] == "]", keys[12:24]
    assert keys[24] == "1" and keys[35] == "=", keys[24:]
    assert keys[8] == "L", keys[8]              # C4
    assert fit_range(28) == 40, fit_range(28)     # C2 -> E3
    assert fit_range(84) == 72, fit_range(84)     # C6 -> C5
    assert fit_range(48) == 48

    acts = build_actions([(0.0, 0.5, 48), (0.0, 0.5, 52)], hold=0.1)
    downs = {a[3] for a in acts if a[2] == "down"}
    assert downs == {"L", "Q"}, downs          # C4 是 'L'，E4 是 'Q'

    # 同一个键连续敲：后一次的按下必须在前一次的抬起之后
    acts = build_actions([(0.0, 0.05, 48), (0.1, 0.05, 48)], hold=0.5)
    down = [a[0] for a in acts if a[2] == "down" and a[3] == "L"]
    up = [a[0] for a in acts if a[2] == "up" and a[3] == "L"]
    assert down[1] >= up[0], (down, up)
    print("self-test OK：36 键映射、八度折叠、同键连击 都正常")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="异环吉他自动弹奏（钢琴键模式：36 个独立音键）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("song", nargs="?", help="谱子：.mid 或简谱 .txt")
    ap.add_argument("--speed", type=float, default=1.0, help="整体速度倍率")
    ap.add_argument("--hold", type=float, default=0.12, help="每个音按住多久（秒），默认 0.12")
    ap.add_argument("--sustain", action="store_true", help="按住到音符实际时长（而不是固定 hold）")
    ap.add_argument("--transpose", type=int, default=0, help="整体移调半音数，默认 0")
    ap.add_argument("--max-notes", type=int, default=0, help="同一时刻最多留几个音（0=不限）")
    ap.add_argument("--melody", action="store_true", help="只弹旋律（= --max-notes 1）")
    ap.add_argument("--countdown", type=float, default=3.0, help="开始前倒计时")
    ap.add_argument("--window", default=None, help="前台窗口标题包含这个子串才弹")
    ap.add_argument("--ignore-focus", action="store_true", help="不检查前台窗口")
    ap.add_argument("--post", action="store_true", help="兼容模式：PostMessage 而不是 SendInput")
    ap.add_argument("--no-scancode", action="store_true", help="用虚拟键码而不是扫描码")
    ap.add_argument("--dry-run", action="store_true", help="只打印时间轴，不按键")
    ap.add_argument("--mapping", action="store_true", help="打印键位表")
    ap.add_argument("--self-test", action="store_true", help="逻辑自测")
    ap.add_argument("--key-test", metavar="KEY", help="只按一下指定键，用来确认游戏键位（如 Z）")
    ap.add_argument("--loop", action="store_true", help="循环，F12 停止")
    ap.add_argument("--limit", type=float, default=0.0, help="只弹开头 N 秒")
    args = ap.parse_args(argv)

    if args.mapping:
        print_mapping()
        return 0
    if args.self_test:
        self_test()
        return 0
    if args.key_test:
        key = "\r" if args.key_test.lower() in ("enter", "return", "\\r") else args.key_test
        sender = Sender(scancode=not args.no_scancode)
        print(f"{args.countdown:.0f} 秒后按一下「{key_label(key)}」，请切到游戏的钢琴键模式听音…")
        for i in range(int(args.countdown), 0, -1):
            print(i, end=" ", flush=True)
            time.sleep(1)
        print()
        sender.key_down(key)
        time.sleep(max(args.hold, 0.08))
        sender.key_up(key)
        sender.release_all()
        print("按完了。")
        return 0
    if not args.song:
        ap.print_help()
        return 2

    path = args.song
    if path.lower().endswith((".mid", ".midi")):
        timeline = pa.read_midi(path)
        base = BASE
    else:
        timeline, base = pa.read_score(path, BASE)
    timeline = [(t, d, m + args.transpose) for t, d, m in timeline]

    max_notes = 1 if args.melody else args.max_notes
    if max_notes:
        before = len(timeline)
        timeline = pa.thin_chords(timeline, max_notes)
        print(f"减薄和声：同一时刻最多留 {max_notes} 个音，{before} → {len(timeline)} 个音符")
    if not timeline:
        print("谱子是空的")
        return 1

    show(timeline)
    if args.dry_run:
        print("\n（--dry-run：预览模式未发送按键）")
        return 0

    actions = build_actions(timeline, args.hold, args.sustain)
    print(f"\n{args.countdown:.0f} 秒后开始，请切到游戏并打开「钢琴键模式」（F12 中途停止）")
    for i in range(int(args.countdown), 0, -1):
        print(i, end=" ", flush=True)
        time.sleep(1)
    print()

    guard = pa._focus_guard(args)
    if guard:
        guard()

    stop = threading.Event()
    pa.start_panic(stop)
    if args.post:
        hwnd = pa.find_window(args.window) if args.window else pa.foreground_hwnd()
        if not hwnd:
            print("兼容模式找不到目标窗口：先用 --window 指定窗口标题")
            return 1
        sender = Sender(scancode=not args.no_scancode, mode="post", hwnd=hwnd)
    else:
        sender = Sender(scancode=not args.no_scancode)

    try:
        pa.play(actions, args.speed, 0.0, stop, sender, guard=guard, loop=args.loop)
    except RuntimeError as e:
        print(f"\n{e}")
        return 1
    except KeyboardInterrupt:
        stop.set()
        print("\n已中断")
    finally:
        sender.release_all()
    print("结束。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
