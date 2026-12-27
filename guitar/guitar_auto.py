# -*- coding: utf-8 -*-
"""《异环》吉他自动弹奏（鼠标选和弦/品格 + 扫弦）。

圆盘操作：
  - 左键点击右侧圆盘的某个和弦/品格扇区，静默选中该和弦（不会发声；仅悬停或右键不会换和弦）；
  - 鼠标移回圆盘内圈琴弦区后：左键 = 上扫音，右键 = 下扫音；
  - R / T 翻页，V 换音色（清音/失真），Z 切模式（和弦 / 品格）。

本模块支持两种圆盘模式，钢琴键模式见 guitar_keys.py。
  和弦模式：4 页，每页 6 个和弦（第 1 页为 G/Am/Bm/C/D/Em）。
  品格模式：5 页，每页 6 个品格（I~VI、VII~XII、XIII~XVIII、XIX~XXIV、Zero）。
  两种模式的圆盘位置相同，校准过一次，切模式后同一个位置可以直接用。

程序按时间轴移动鼠标并扫弦。

用法：
  python guitar_auto.py --calibrate 1              # 第一次用：校准第 1 页（和弦模式）
  python guitar_auto.py --calibrate 1 --mode fret  # 品格模式第 1 页（位置相同可跳过）
  python guitar_auto.py --click-test G --window 异环  # 选中 G 并下扫一次
  python guitar_auto.py songs/example.txt --dry-run     # 看时间轴，不动鼠标
  python guitar_auto.py songs/example.txt --window 异环 # 实际演奏（3 秒倒计时，F12 急停）

谱子格式（.txt）：
  mode chord              # chord（默认）或 fret
  tempo 96                # 每分钟拍数
  pattern D-DU-UDU        # 一小节 4 拍里的扫弦槽位：D=下扫(右) U=上扫(左) -=空
  page 1                  # 起始页：开始弹时游戏要停在这一页
  G:4                     # 和弦:拍数。G 弹 4 拍（一小节）
  Em:4
  page 2                  # 中途换页：从这一行开始改用第 2 页，程序会自动按 T/R 翻页
  Cmaj7:4
  page 1                  # 也可以翻回来
  D:4
  C:4  D:4                # 一行写多个也行

pattern 的长度就是一小节里的槽位数，8 个字符 = 八分音符扫弦，16 个 = 十六分。
换页时程序会提前一点（默认 0.45 秒）按 R/T，并保证不和上一小节的扫弦、下一小节第一下重叠。
"""

import argparse
import ctypes
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "piano"))
import piano_auto as pa  # noqa: E402  复用 F12 急停、精确定时、前台窗口检测
import cli_common  # noqa: E402


def _enable_dpi_awareness():
    """在创建窗口之前启用真实像素坐标。Win32 BOOL 与 HRESULT 成功值不同。"""
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except (AttributeError, OSError):
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


_enable_dpi_awareness()


def _preferred_file():
    folder = os.path.join(pa.app_root(), "guitar")
    local = os.path.join(folder, "chords.local.json")
    if not getattr(sys, "frozen", False) and os.path.isfile(local):
        return local
    return os.path.join(folder, "chords.json")


def _file_version(path):
    """记录写入被拒时原文件的身份，避免下一次误读别的便携目录的回退配置。"""
    try:
        if not os.path.exists(path):
            # 初次保存就被 ACL 拒绝时只有目录可供识别，仍可在下次启动时找回校准。
            folder = os.stat(os.path.dirname(path))
            return [folder.st_dev, folder.st_ino, None]
        stat = os.stat(path)
        return [stat.st_dev, stat.st_ino, stat.st_mtime_ns]
    except OSError:
        return None


def _fallback_file(portable):
    """按安装目录隔离，原文件缺失或无法 stat 时也不会共用可写文件。"""
    folder = os.path.normcase(os.path.realpath(os.path.dirname(portable)))
    identity = hashlib.sha256(os.fsencode(folder)).hexdigest()[:24]
    return os.path.join(pa.default_state_dir(), f"chords-{identity}.json")


def _can_write(path):
    return (os.access(os.path.dirname(path), os.W_OK)
            and (not os.path.exists(path) or os.access(path, os.W_OK)))


def _matches_version(path, portable):
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8-sig") as src:
            saved = json.load(src)
        version = _file_version(portable)
        return version is not None and isinstance(saved, dict) and saved.get("_fallback_for") == version
    except (OSError, ValueError, RecursionError):
        return False


def resolve_chords_file():
    """只读选址。兼容旧版回退文件，但只有能确认归属时才读取，保存时不再写入旧路径。"""
    portable = _preferred_file()
    fallback = _fallback_file(portable)
    if not os.path.isfile(fallback):
        legacy = os.path.join(pa.default_state_dir(), "chords.json")
        if _matches_version(legacy, portable):
            return legacy
    if not _can_write(portable) or _matches_version(fallback, portable):
        return fallback
    return portable


CHORDS_FILE = resolve_chords_file()

# 圆盘 6 个扇区，从正上方开始顺时针
WHEEL_ORDER = ("上方", "右上", "右下", "下方", "左下", "左上")

CHORD_PAGES = {
    "1": ["G", "Am", "Bm", "C", "D", "Em"],
    "2": ["Cmaj7", "C7", "Cm7", "G7", "C9", "Cm9"],
    "3": ["C5", "D5", "G5", "A5", "Cmaj9", "Cadd9"],
    "4": ["G/B", "Am7/G", "D/F#", "F/A", "A", "Dm"],
}

FRET_PAGES = {
    "1": ["I", "II", "III", "IV", "V", "VI"],
    "2": ["VII", "VIII", "IX", "X", "XI", "XII"],
    "3": ["XIII", "XIV", "XV", "XVI", "XVII", "XVIII"],
    "4": ["XIX", "XX", "XXI", "XXII", "XXIII", "XXIV"],
    "5": ["Zero", "Zero", "Zero", "Zero", "Zero", "Zero"],
}

MODES = ("chord", "fret")
MODE_NAMES = {"chord": "和弦", "fret": "品格"}


def page_table(page, mode):
    return (FRET_PAGES if mode == "fret" else CHORD_PAGES).get(str(page))


def validate_page(page, mode, name=None, line=""):
    if mode not in MODES:
        raise ValueError(f"{line}未知圆盘模式「{mode}」。")
    names = page_table(page, mode)
    if not names:
        maximum = len(FRET_PAGES if mode == "fret" else CHORD_PAGES)
        raise ValueError(f"{line}{MODE_NAMES[mode]}模式页码必须在 1 到 {maximum} 之间，收到「{page}」。")
    if name is not None and name not in names:
        raise ValueError(f"{line}{MODE_NAMES[mode]}「{name}」不属于第 {page} 页。"
                         f"本页可用：{'、'.join(dict.fromkeys(names))}。")
    return str(page)


def known_slot(name):
    """已知名字 -> 扇区序号（0=上，顺时针）。校准迁移用。"""
    for table in (CHORD_PAGES, FRET_PAGES):
        for names in table.values():
            if name in names:
                return names.index(name)
    return None

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
CURSOR_TOLERANCE = 2  # 屏幕像素，每个方向分别核验

if sys.platform != "win32":  # pragma: no cover
    print("这个工具是 Windows 专用的（SendInput 鼠标模拟）。")
    sys.exit(1)

USER32 = ctypes.WinDLL("user32", use_last_error=True)
USER32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
USER32.SetCursorPos.restype = wt.BOOL
USER32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(pa.INPUT), ctypes.c_int)
USER32.SendInput.restype = wt.UINT
USER32.GetSystemMetrics.argtypes = (ctypes.c_int,)
USER32.GetSystemMetrics.restype = ctypes.c_int


class _POINT(ctypes.Structure):
    _fields_ = (("x", wt.LONG), ("y", wt.LONG))


USER32.GetCursorPos.argtypes = (ctypes.POINTER(_POINT),)
USER32.GetCursorPos.restype = wt.BOOL
USER32.GetClientRect.argtypes = (wt.HWND, ctypes.POINTER(wt.RECT))
USER32.GetClientRect.restype = wt.BOOL
USER32.ClientToScreen.argtypes = (wt.HWND, ctypes.POINTER(_POINT))
USER32.ClientToScreen.restype = wt.BOOL
USER32.IsIconic.argtypes = (wt.HWND,)
USER32.IsIconic.restype = wt.BOOL
USER32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
USER32.GetAsyncKeyState.restype = wt.SHORT


def client_rect(hwnd):
    """游戏客户区的 (屏幕左边, 屏幕顶部, 宽, 高)。最小化或不可读时返回 None。"""
    if not hwnd:
        return None
    rect, origin = wt.RECT(), _POINT()
    try:
        if USER32.IsIconic(hwnd) or not USER32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        if not USER32.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None
    except (OSError, ctypes.ArgumentError):
        return None
    if rect.right <= 0 or rect.bottom <= 0:
        return None
    return origin.x, origin.y, rect.right, rect.bottom


def cursor_pos():
    pt = _POINT()
    if not USER32.GetCursorPos(ctypes.byref(pt)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pt.x, pt.y


def virtual_desktop():
    """虚拟桌面左上角及宽高，副屏可位于主屏左侧或上方。"""
    return [USER32.GetSystemMetrics(index) for index in (76, 77, 78, 79)]


def set_cursor(x, y):
    """把鼠标挪到屏幕坐标 (x, y)。

    优先用 SendInput 绝对移动：这样游戏收到的是真正的鼠标输入事件；
    被系统忽略时退回 SetCursorPos。
    """
    x, y = int(x), int(y)
    vx, vy, vw, vh = virtual_desktop()
    if not (vx <= x < vx + vw and vy <= y < vy + vh):
        raise RuntimeError(f"坐标 ({x}, {y}) 超出当前虚拟桌面，请重新验证圆盘。")
    nx = int(round((x - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((y - vy) * 65535 / max(1, vh - 1)))
    inp = pa.INPUT()
    inp.type = 0
    inp.mi = pa._MOUSEINPUT(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0)
    if USER32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(pa.INPUT)) != 1:
        raise RuntimeError("SendInput 未能移动鼠标。请检查窗口焦点与权限。若游戏权限更高，"
                           "Windows UIPI 可能阻止输入，可在界面选择「以管理员身份重启（UAC）」。")

    px, py = cursor_pos()
    if abs(px - x) <= CURSOR_TOLERANCE and abs(py - y) <= CURSOR_TOLERANCE:
        return
    if not USER32.SetCursorPos(x, y):
        raise RuntimeError(
            f"移动鼠标到 ({x}, {y}) 失败：系统拒绝了鼠标输入。"
            "请检查鼠标是否被锁定。默认以普通权限运行，游戏权限更高时可按需通过 UAC 重启。"
        )
    px, py = cursor_pos()
    if abs(px - x) > CURSOR_TOLERANCE or abs(py - y) > CURSOR_TOLERANCE:
        raise RuntimeError(f"移动鼠标到 ({x}, {y}) 失败：现在在 ({px}, {py})")


def send_mouse(flags):
    inp = pa.INPUT()
    inp.type = 0  # INPUT_MOUSE
    inp.mi = pa._MOUSEINPUT(0, 0, 0, flags, 0, 0)
    n = USER32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(pa.INPUT))
    if n != 1:
        raise ctypes.WinError(ctypes.get_last_error())


# ============================================================
# 一、谱子解析
# ============================================================

class Sheet:
    def __init__(self, tempo=96.0, pattern="D-DU-UDU", page=None, mode="chord", blocks=None):
        self.tempo = tempo
        self.pattern = pattern
        self.page = page          # 起始页（第一条 page 指令）
        self.mode = mode
        self.blocks = blocks or []  # [(和弦名/品格名, 拍数, 所在页)]


def parse_sheet(text, *, default_mode="chord"):
    """解析和弦谱文本。坏行直接报错，免得弹到一半才发现。"""
    sheet = Sheet(mode=default_mode)
    cur_page = None
    page_lines = []
    block_lines = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        # 注释始于行首或空白后的 #，保留 D/F# 等和弦中的升号。
        line = re.split(r"(?<!\S)#", raw, maxsplit=1)[0].strip()
        if not line:
            continue
        parts = line.replace("=", " ").split()
        key = parts[0].lower() if parts else ""
        if key in ("tempo", "bpm", "pattern", "mode", "page") and len(parts) != 2:
            raise ValueError(f"第 {lineno} 行 {key} 后应填写一个值。")
        if key in ("tempo", "bpm"):
            sheet.tempo = pa.checked_number(float(parts[1]), f"第 {lineno} 行速度 BPM")
        elif key == "pattern":
            sheet.pattern = parts[1]
        elif key == "page":
            value = parts[1]
            page_lines.append((lineno, value))
            if sheet.page is None:
                sheet.page = value   # 第一条 page：开始弹时游戏停在这一页
            cur_page = value
        elif key == "mode":
            value = parts[1].lower()
            if value in ("品格", "fret", "scale"):
                sheet.mode = "fret"
            elif value in ("和弦", "chord"):
                sheet.mode = "chord"
            else:
                raise ValueError(f"第 {lineno} 行 mode 只能是 chord 或 fret：{value!r}")
        else:
            for token in line.replace("|", " ").split():
                if ":" not in token:
                    raise ValueError(f"第 {lineno} 行无法解析 {token!r}（格式应为 和弦:拍数，如 G:4）")
                name, beats = token.rsplit(":", 1)
                try:
                    beats = float(beats)
                except ValueError:
                    raise ValueError(f"第 {lineno} 行拍数不对：{token!r}")
                pa.checked_number(beats, f"第 {lineno} 行拍数", allow_zero=True)
                block_lines.append(lineno)
                sheet.blocks.append((name.strip(), beats, cur_page or sheet.page or "1"))
    for lineno, page in page_lines:
        validate_page(page, sheet.mode, line=f"第 {lineno} 行：")
    for lineno, (name, _, page) in zip(block_lines, sheet.blocks):
        validate_page(page, sheet.mode, name, line=f"第 {lineno} 行：")
    if not sheet.blocks:
        raise ValueError("谱子里没有和弦或品格。")
    validate_pattern(sheet.pattern)
    return sheet


def validate_pattern(pattern):
    if not pattern or any(ch not in "DU-" for ch in pattern.upper()):
        raise ValueError("扫弦节奏 pattern 只能使用 D、U 和 -，且不能为空。")
    if not pattern.strip("-"):
        raise ValueError("扫弦节奏 pattern 至少需要一次 D 或 U，不能全是休止。")


def read_sheet(path, *, default_mode="chord"):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return parse_sheet(f.read(), default_mode=default_mode)
    except UnicodeDecodeError:
        raise ValueError(
            "这不是文本曲谱（看起来是 MIDI 或别的二进制文件）。"
            "和弦圆盘可以直接读 MIDI（会自动配和弦）；品格模式需要 .txt 品格谱。"
        )


# ============================================================
# MIDI -> 和弦进行（圆盘模式用）
# ============================================================

NOTE_PC = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5,
           "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}

# 游戏圆盘里每个和弦包含的音（按乐理，忽略八度）
CHORD_TONES = {
    "G": (7, 11, 2), "Am": (9, 0, 4), "Bm": (11, 2, 6),
    "C": (0, 4, 7), "D": (2, 6, 9), "Em": (4, 7, 11),
    "Cmaj7": (0, 4, 7, 11), "C7": (0, 4, 7, 10), "Cm7": (0, 3, 7, 10),
    "G7": (7, 11, 2, 5), "C9": (0, 4, 7, 10, 2), "Cm9": (0, 3, 7, 10, 2),
    "C5": (0, 7), "D5": (2, 9), "G5": (7, 2), "A5": (9, 4),
    "Cmaj9": (0, 4, 7, 11, 2), "Cadd9": (0, 4, 7, 2),
    "G/B": (7, 11, 2), "Am7/G": (9, 0, 4, 7), "D/F#": (2, 6, 9), "F/A": (5, 9, 0),
    "A": (9, 1, 4), "Dm": (2, 5, 9),
}
CHORD_BASS = {"G/B": 11, "Am7/G": 7, "D/F#": 6, "F/A": 9,
              "G": 7, "Am": 9, "Bm": 11, "C": 0, "D": 2, "Em": 4,
              "Cmaj7": 0, "C7": 0, "Cm7": 0, "G7": 7, "C9": 0, "Cm9": 0,
              "C5": 0, "D5": 2, "G5": 7, "A5": 9, "Cmaj9": 0, "Cadd9": 0,
              "A": 9, "Dm": 2}
CHORD_PAGE_OF = {name: page for page, names in CHORD_PAGES.items() for name in names}


def _first_bpm(tempos):
    # 同 tick 时最后一条速度事件生效。仅在导出文本时格式化 BPM。
    if not tempos:
        return 120.0
    first = tempos[0][0]
    us = next(us for tick, us in reversed(tempos) if tick == first)
    return 60_000_000.0 / pa.checked_number(us, "MIDI 每拍微秒数")


def _best_chord(weights, bass_pc=None):
    """weights: {音级: 权重}，返回最像的圆盘和弦名。"""
    total = sum(weights.values())
    if total <= 0:
        return None
    present = {pc for pc, weight in weights.items() if weight > 0}
    best_name, best_score = None, -9.0
    for name, tones in CHORD_TONES.items():
        tones = set(tones)
        inside = sum(w for pc, w in weights.items() if pc in tones)
        if inside < total * 0.4:
            continue
        outside = total - inside
        score = inside / total - 0.55 * outside / total
        # 覆盖率相同，优先选择实际听到的音集。避免大三和弦吞掉五度和弦，
        # 或 C9 / Cmaj9 在缺少七音时压过 Cadd9。单音仍优先常用页。
        if len(present) >= 2:
            score -= 0.04 * len(tones - present)
        if bass_pc is not None and CHORD_BASS.get(name) == bass_pc:
            score += 0.08
        score -= 0.002 * (int(CHORD_PAGE_OF.get(name, "1")) - 1)
        if score > best_score:
            best_name, best_score = name, score
    return best_name


def midi_to_sheet(path, pattern="D-DU-UDU", beats_per_bar=4):
    """把 MIDI 按小节切成和弦，生成圆盘可用的谱子。

    返回 (sheet, progression, text)。识别不出来的小节沿用上一个和弦。
    """
    division, tempos, notes = pa.read_midi_ticks(path)
    if not notes:
        raise ValueError("MIDI 里没有音符")
    bpm = _first_bpm(tempos)
    # 按原始 tick 划分小节，避免 BPM 取整、速度变化或键盘最短按键时长多算一小节。
    bar = pa.checked_number(beats_per_bar, "每小节拍数") * division
    if bar < 1 or not math.isfinite(bar):
        raise ValueError("每小节至少需要 1 tick。")
    end_tick = max(end for _, end, _ in notes)
    nbars = -(-end_tick // bar) if isinstance(bar, int) else math.ceil(end_tick / bar)
    if nbars > 1_000_000:
        raise ValueError("MIDI 小节数异常，请检查文件的时间格式。")
    progression = []
    prev = None
    # read_midi_ticks 按起音时间排序。跨小节的长音保留到结束，新音只入队一次。
    active = []
    index = 0
    for b in range(nbars):
        b0, b1 = b * bar, (b + 1) * bar
        active = [note for note in active if note[1] > b0]
        while index < len(notes) and notes[index][0] < b1:
            active.append(notes[index])
            index += 1
        weights = {}
        lowest = None
        for s, end, m in active:
            ov = min(end, b1) - max(s, b0)
            if ov <= 0:
                continue
            pc = m % 12
            weights[pc] = weights.get(pc, 0.0) + ov
            if lowest is None or m < lowest:
                lowest = m
        name = _best_chord(weights, lowest % 12) if weights else None
        if not name:
            name = prev or "C"
        progression.append(name)
        prev = name

    lines = ["mode chord", f"tempo {bpm:g}", f"pattern {pattern}", "page 1"]
    cur_page = "1"
    for name in progression:
        page = CHORD_PAGE_OF.get(name, "1")
        if page != cur_page:
            lines.append(f"page {page}")
            cur_page = page
        lines.append(f"{name}:{beats_per_bar:g}")
    text = "\n".join(lines) + "\n"
    return parse_sheet(text), progression, text


def save_chord_sheet(midi_path, output_path, text, *, force=False):
    """CLI 和另存为对话框共用扩展名及原文件保护。"""
    if os.path.splitext(output_path)[1].lower() != ".txt":
        raise ValueError("和弦谱必须保存为 .txt 文件。")
    if os.path.exists(output_path) and os.path.samefile(midi_path, output_path):
        raise ValueError("不能覆盖原 MIDI 文件。")
    try:
        pa.write_text_atomic(output_path, text, overwrite=force)
    except FileExistsError as exc:
        raise ValueError(f"目标文件已存在：{output_path}。如确认覆盖，请显式添加 --force。") from exc


FLIP_HOLD = 0.05
FLIP_GAP = 0.14
MIN_HOVER = 0.01


def check_strums(events, speed):
    """仅移动或翻页不构成演奏。首扫也需要悬停，所以有效轮次必有正时长。"""
    if not any(kind in ("down", "up") for _, kind, _ in events):
        raise ValueError("当前时间段没有扫弦动作，请检查拍数、pattern 或 --limit。")
    pa.checked_number(events[-1][0] / speed, "扫弦总时长")


def build_events(sheet, hover=0.05, switch_lead=0.45, start_page=None, *,
                 speed=1.0, click_hold=0.02):
    """按谱面秒返回动作。翻页、点击和悬停占用真实时间，由 speed 换回谱面时间。"""
    pa.checked_number(speed, "速度倍率")
    pa.checked_number(click_hold, "扫弦按住时长")
    pa.checked_number(hover, "悬停延时", allow_zero=True)
    pa.checked_number(switch_lead, "翻页提前量", allow_zero=True)
    validate_pattern(sheet.pattern)
    beat = pa.checked_number(60.0 / pa.checked_number(sheet.tempo, "速度 BPM"), "每拍时长")
    slot = pa.checked_number(4.0 * beat / len(sheet.pattern), "扫弦间隔")
    hover = pa.checked_number(max(hover, MIN_HOVER) * speed, "实际悬停延时")
    click = pa.checked_number(click_hold * speed, "实际扫弦时长")
    lead = pa.checked_number(switch_lead * speed, "实际翻页提前量", allow_zero=True)
    if sheet.page is not None:
        validate_page(sheet.page, sheet.mode)
    page = sheet.page if start_page in (None, "") else start_page
    current = validate_page(page, sheet.mode) if page is not None else None
    events = []
    t = available = 0.0
    last = None
    last_strum = None
    slots_left = 1_000_000  # 拒绝损坏谱子中会耗尽内存的槽位数
    for name, beats, page in sheet.blocks:
        page = validate_page(page, sheet.mode, name)
        if not pa.checked_number(beats, "拍数", allow_zero=True):
            continue
        dur = pa.checked_number(beats * beat, "段落时长")
        count = beats * (len(sheet.pattern) / 4)
        if count > slots_left:
            raise ValueError("扫弦槽位数过大，请检查拍数和节奏型。")
        n = round(count)
        slots_left -= n
        if current is not None and page != current:
            flip = abs(int(page) - int(current)) * (FLIP_HOLD + FLIP_GAP) * speed
            # 能提前时预留完整翻页时间，来不及时顺延后续动作，不挤掉悬停。
            switch = max(available, t - max(lead, flip))
            if last_strum is not None:
                switch = max(switch, last_strum + 0.06 * speed)
            events.append((switch, "switch", page))
            available = switch + flip
            last = None
        current = page
        if name != last:
            move = max(available, t - hover * 0.5)
            events.append((move, "move", name))
            available = move + hover
            last = name
        for j in range(n):
            ch = sheet.pattern[j % len(sheet.pattern)].upper()
            if ch == "-":
                continue
            nominal = t + j * slot + (hover if j == 0 else 0.0)
            if available > nominal:
                t += available - nominal
            ts = pa.checked_number(max(available, nominal), "扫弦时间", allow_zero=True)
            events.append((ts, "down" if ch == "D" else "up", name))
            last_strum = ts
            available = ts + click
        t = pa.checked_number(t + dur, "曲谱总时长")
    check_strums(events, speed)
    return events


# ============================================================
# 二、和弦坐标（校准结果）
# ============================================================

def _hexagon(cx, cy, dx, dy):
    """从中心到上扇区的向量顺时针旋转，每次 60°，只在输出时取整。"""
    points = []
    for i in range(6):
        angle = i * math.pi / 3
        c, s = math.cos(angle), math.sin(angle)
        points.append([round(cx + dx * c - dy * s), round(cy + dx * s + dy * c)])
    if len({tuple(p) for p in points}) != 6:
        raise ValueError("扇区间距过小，请重新记录上方和下方。")
    return points


def hexagon_from_two_points(top, bottom):
    x1, y1 = top
    x2, y2 = bottom
    if y2 <= y1:
        raise ValueError("请先记录上方，再记录下方。下方点需要低于上方点。")
    return _hexagon((x1 + x2) / 2, (y1 + y2) / 2, (x1 - x2) / 2, (y1 - y2) / 2)


def estimate_wheel(rect):
    if not rect or min(rect[2:]) <= 0:
        raise ValueError("无法读取游戏客户区，请恢复游戏窗口并核对标题。")
    left, top, w, h = rect
    points = _hexagon(left + 0.6928 * w, top + 0.4441 * h, 0, -0.1706 * h)
    relative_positions(points, rect)  # 拒绝最小化、过窄等无效客户区
    return points


def wheel_center(points):
    """由圆盘扇区坐标求内圈扫弦中心；仅单点时回退该点。"""
    unique = list(dict.fromkeys(tuple(xy) for xy in points if xy))
    if not unique:
        return None
    return [round(sum(x for x, _ in unique) / len(unique)),
            round(sum(y for _, y in unique) / len(unique))]


def relative_positions(points, rect):
    """绝对像素 -> 客户区比例。绝对位置始终保留，旧文件可继续使用。"""
    left, top, w, h = rect
    if w <= 0 or h <= 0:
        raise ValueError("游戏客户区大小无效。")
    result = [[(x - left) / w, (y - top) / h] for x, y in points]
    if not all(0 <= value < 1 for pair in result for value in pair):
        raise ValueError("扇区超出游戏客户区，请核对游戏窗口和鼠标位置。")
    return result


def absolute_positions(relative, rect):
    left, top, w, h = rect
    return [[left + min(w - 1, round(rx * w)), top + min(h - 1, round(ry * h))]
            for rx, ry in relative]


def _pixel_pair(value):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value)


def _validate_geometry(entry):
    screen = entry.get("screen")
    if screen is not None and (not _pixel_pair(screen) or min(screen) <= 0):
        raise ValueError("校准文件的屏幕分辨率无效。")
    desktop = entry.get("virtual_desktop")
    if desktop is not None and (not isinstance(desktop, list) or len(desktop) != 4
                                or not all(type(n) is int for n in desktop) or min(desktop[2:]) <= 0):
        raise ValueError("校准文件的虚拟桌面范围无效。")


def _valid_relative(value):
    return (isinstance(value, list) and len(value) == 6
            and all(isinstance(pair, list) and len(pair) == 2
                    and all(type(n) in (float, int) and 0 <= n < 1 for n in pair)
                    for pair in value))


def load_chords():
    """只读取实际校准文件。首次运行或删除后保持空页，不自动套用示例。"""
    return _read_chords(CHORDS_FILE)


def _read_chords(path):
    if not os.path.isfile(path):
        return {"pages": {}}
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        # json.load 会接受 NaN、Infinity 和孤立代理项。草稿将保留扩展字段，
        # 因此读入时就检查它能否按保存格式写回，避免重新校准后仍然无法保存。
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError) as exc:
        raise ValueError("校准文件损坏，请重新校准圆盘。") from exc
    if not isinstance(data, dict) or not isinstance(data.get("pages", {}), dict):
        raise ValueError("校准文件格式错误，请重新校准圆盘。")
    data.pop("_fallback_for", None)
    data.setdefault("pages", {})
    _validate_geometry(data)

    # 旧格式 {页码: {名字: [x,y]}} -> 新格式 {页码: {"names": [...], "pos": [[x,y] x6]}}
    for key, val in list(data["pages"].items()):
        if key not in FRET_PAGES or not isinstance(val, dict):
            raise ValueError(f"校准文件第 {key} 页格式错误。")
        if "pos" not in val:
            pos = [None] * len(WHEEL_ORDER)
            for name, xy in val.items():
                idx = known_slot(name)
                if idx is None or pos[idx] is not None:
                    if None not in pos:
                        break
                    idx = pos.index(None)
                pos[idx] = xy
            val = data["pages"][key] = {"names": list(val), "pos": pos}
        val.setdefault("names", [])
        _validate_geometry(val)
        slots = val["pos"]
        if (not isinstance(val["names"], list) or not all(isinstance(n, str) for n in val["names"])
                or not isinstance(slots, list) or len(slots) > len(WHEEL_ORDER)
                or any(xy is not None and not _pixel_pair(xy) for xy in slots)):
            raise ValueError(f"校准文件第 {key} 页坐标无效。")
        if "relative" in val and (not _valid_relative(val["relative"]) or len(slots) != 6 or not all(slots)):
            raise ValueError(f"校准文件第 {key} 页相对坐标无效。")
    if "wheel_page" in data and data["wheel_page"] not in calibrated_pages(data):
        raise ValueError("校准文件的共用圆盘页无效。")
    return data


def load_for_calibration(warn=print):
    """损坏时允许从空页开始，用户选择保存前不改动原文件。"""
    try:
        return load_chords()
    except ValueError as exc:
        warn(f"{exc} 本次从空页开始，保存时将保留损坏的原文件或备份。")
        return {"pages": {}}


def _write_chords(target, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    try:
        _read_chords(target)
    except ValueError:
        # 只在明确保存时备份，不覆盖已有备份，也不改写用户取消的校准。
        with open(target, "rb") as src, tempfile.NamedTemporaryFile(
                dir=os.path.dirname(target), prefix=os.path.basename(target) + ".", suffix=".bak",
                delete=False) as backup:
            backup.write(src.read())
    pa.write_text_atomic(target, text)


def save_chords(data):
    global CHORDS_FILE
    portable = _preferred_file()
    fallback = _fallback_file(portable)
    legacy = os.path.join(pa.default_state_dir(), "chords.json")
    target = portable if CHORDS_FILE in (fallback, legacy) else CHORDS_FILE
    version = _file_version(target)
    # 旧源码配置仍可读取。首次保存时写入已忽略的副本，保留受版本控制的空页。
    folder = os.path.join(pa.app_root(), "guitar")
    if not getattr(sys, "frozen", False) and target == os.path.join(folder, "chords.json"):
        target = os.path.join(folder, "chords.local.json")
    if _can_write(target):
        try:
            _write_chords(target, data)
            CHORDS_FILE = target
            return
        except OSError:
            # ACL 拒绝实际写入时再切到用户目录。
            pass
    os.makedirs(os.path.dirname(fallback), exist_ok=True)
    _write_chords(fallback, dict(data, _fallback_for=version) if version else data)
    CHORDS_FILE = fallback


def page_slots(data, page, rect=None):
    entry = data.get("pages", {}).get(str(page))
    if not entry:
        return None
    if rect and entry.get("relative"):
        return absolute_positions(entry["relative"], rect)
    return entry.get("pos")


def calibrated_pages(data):
    return [p for p in data.get("pages", {}) if any(page_slots(data, p) or ())]


def _coordinate_sources(data, page, requested):
    """让实弹和校准警告使用同一套跨页回退规则。"""
    pages = calibrated_pages(data)
    if not pages:
        return {}
    if data.get("wheel_page") in pages:
        return {str(p): data["wheel_page"] for p in requested}
    fallback = str(page) if str(page) in pages else pages[0]
    return {str(p): str(p) if str(p) in pages else fallback for p in requested}


def wheel_slots(data, page, rect=None):
    """取实际使用页的六个扇区，包括只有一个名字的 Zero 页。"""
    source = _coordinate_sources(data, page, [page]).get(str(page))
    return page_slots(data, source, rect) if source else None


def coords_for(data, page, mode="chord", warn=print, rect=None):
    """模式 -> {名字: (x, y)}。

    圆盘 6 个扇区的位置和页码、模式都无关（换页只是换名字表），
    所以拿任意一页校准好的坐标，就能给所有页的名字定位：
    跨页谱子里同一个 coords 字典要能同时查到第 1 页和第 2 页的和弦。
    """
    validate_page(page, mode)
    table = FRET_PAGES if mode == "fret" else CHORD_PAGES
    sources = _coordinate_sources(data, page, table)
    source = sources.get(str(page))
    if source and str(page) != source and warn:
        warn(f"第 {page} 页共用第 {source} 页的圆盘坐标。")
    merged = {}
    for pkey, source in sources.items():
        for name, xy in zip(table[pkey], page_slots(data, source, rect)):
            if xy:
                merged.setdefault(name, xy)
    return merged


def screen_size():
    return [USER32.GetSystemMetrics(0), USER32.GetSystemMetrics(1)]


def with_calibration(data, page, mode, points, rect=None, *, shared=True):
    """生成独立的待保存副本。保留旧页及其校准环境，GUI 新校准在所有页共用。"""
    page = validate_page(page, mode)
    points = [list(xy) for xy in points]
    if len(points) != 6 or not all(_pixel_pair(xy) for xy in points):
        raise ValueError("请记录完整的 6 个圆盘扇区。")
    if any(duplicate_slots(points)):
        raise ValueError("扇区坐标重复，请重新记录。")
    pages = {key: dict(entry) for key, entry in data.get("pages", {}).items()}
    for saved in pages.values():
        for field in ("screen", "virtual_desktop"):
            if data.get(field):
                saved.setdefault(field, data[field])
    geometry = {"screen": screen_size(), "virtual_desktop": virtual_desktop()}
    entry = {"names": list(page_table(page, mode)), "pos": points, **geometry}
    if rect:
        entry["relative"] = relative_positions(points, rect)
    pages[page] = entry
    result = dict(data, pages=pages, **geometry)
    if shared:
        result["wheel_page"] = page
    else:
        result.pop("wheel_page", None)
    return result


def duplicate_slots(slots):
    """不同页共用扇区很正常，只比较同一页内的原始坐标。"""
    seen = {}
    for i, xy in enumerate(slots):
        if xy is None:
            continue
        key = tuple(xy)
        if key in seen:
            yield seen[key], i
        else:
            seen[key] = i


def calibration_warnings(data, page, used_pages):
    warnings = []
    current = screen_size()
    desktop = virtual_desktop()
    sources = _coordinate_sources(data, page, used_pages)
    for source in sorted(set(sources.values())):
        saved = data["pages"][source].get("screen") or data.get("screen")
        if saved and current != saved:
            warnings.append(f"当前屏幕分辨率 {current[0]}×{current[1]} 与第 {source} 页校准时的 "
                            f"{saved[0]}×{saved[1]} 不一致。")
        original = data["pages"][source].get("virtual_desktop") or data.get("virtual_desktop")
        if original and desktop != original:
            warnings.append(f"虚拟桌面范围已从 {original} 变为 {desktop}，请验证第 {source} 页的扇区。")
        for a, b in duplicate_slots(page_slots(data, source)):
            warnings.append(f"第 {source} 页「{WHEEL_ORDER[a]}」和「{WHEEL_ORDER[b]}」坐标重复。")
    return warnings


def _beep(freq=880, ms=120):
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:
        pass


def calibrate(page, names=None, mode="chord", *, window=None):
    page_key = validate_page(page, mode)
    expected = page_table(page, mode)
    names = expected if names is None else list(names)
    if len(names) != 6:
        raise ValueError("校准应提供 6 个扇区名称。")
    for name in names:
        validate_page(page_key, mode, name)
    if names != expected:
        raise ValueError(f"第 {page_key} 页扇区名称和顺序必须与内置表一致（从上方顺时针）："
                         + "、".join(expected))
    data = load_for_calibration()
    points = []
    target = rect = None

    print(f"校准第 {page_key} 页（{MODE_NAMES.get(mode, mode)}模式）：进游戏、打开吉他界面。")
    print("扇区顺序：上方 → 右上 → 右下 → 下方 → 左下 → 左上。")
    print("每个 3 秒倒计时（有滴滴声），'叮' 一声时记录当前位置。")
    for i, name in enumerate(names):
        sector = WHEEL_ORDER[i]
        print(f"\n  >>> 现在把鼠标移到【{sector}】的「{name}」扇区，别动")
        for k in (3, 2, 1):
            print(f"      {k}…", end="", flush=True)
            _beep(440, 60)
            time.sleep(1)
        if window:
            hwnd = pa.foreground_hwnd()
            if not hwnd or window.casefold() not in pa._win_title(hwnd).casefold():
                raise RuntimeError("前台窗口不匹配，已取消校准，原文件未更改。")
            if target is None:
                target, rect = hwnd, client_rect(hwnd)
            elif hwnd != target or (rect and client_rect(hwnd) != rect):
                raise RuntimeError("游戏窗口已切换或移动，已取消校准，原文件未更改。")
        x, y = cursor_pos()
        if rect:
            relative_positions([(x, y)], rect)
        _beep()
        points.append([x, y])
        print(f"  [OK] 「{name}」= ({x}, {y})")
        time.sleep(0.8)
    data = with_calibration(data, page_key, mode, points, rect, shared=False)
    save_chords(data)

    print(f"\n已保存到 {CHORDS_FILE}（屏幕 {data['screen'][0]}x{data['screen'][1]}）")
    print("已同时保存相对坐标，圆盘可以跟随游戏窗口移动。" if rect else
          "未取得游戏客户区，已保存绝对坐标。如需随窗口移动，请指定 --window 并保持游戏在前台。")
    return 0


def _print_table(mode, page=None, *, write=print):
    table = FRET_PAGES if mode == "fret" else CHORD_PAGES
    title = MODE_NAMES.get(mode, mode)
    for pkey in sorted(table, key=int):
        mark = " ←" if page is not None and str(page) == pkey else ""
        write(f"\n第 {pkey} 页{mark}（{title}模式）")
        for sector, name in zip(WHEEL_ORDER, table[pkey]):
            write(f"  {sector:<3} {name}")


def print_mapping(page=None, mode="chord", *, write=print):
    if page is not None:
        validate_page(page, mode)
    data = load_chords()
    if not calibrated_pages(data):
        write("还没有校准坐标。下面是游戏里的圆盘布局，校准前先对照一下：")
        _print_table(mode, page, write=write)
        if getattr(sys, "frozen", False):
            write("\n请点击「按窗口自动估算」或「2 点快速校准（上 + 下）」，验证后保存。")
        else:
            write("\n校准命令：python guitar_auto.py --calibrate 1")
        write("（两种模式共用坐标，校准一次即可。）")
        return
    if data.get("screen"):
        write(f"最近一次校准的屏幕：{data['screen'][0]}x{data['screen'][1]}")
    if data.get("wheel_page"):
        source = data["wheel_page"]
        kind = "客户区相对坐标，保留绝对位置" if data["pages"][source].get("relative") else "绝对坐标"
        write(f"和弦与品格的所有页共用第 {source} 页的校准（{kind}）。")
    write(f"\n圆盘布局（{MODE_NAMES.get(mode, mode)}模式，扇区按 上→右上→右下→下→左下→左上）：")
    _print_table(mode, page, write=write)
    write("\n已保存的绝对坐标：")
    for pkey, entry in data["pages"].items():
        if not isinstance(entry, dict):
            continue
        labels = page_table(pkey, mode) or entry.get("names") or []
        pos = entry.get("pos") or []
        write(f"  第 {pkey} 页：" + "  ".join(
            f"{name}={tuple(pos[i]) if i < len(pos) and pos[i] else '未校准'}"
            for i, name in enumerate(labels)
        ))


# ============================================================
# 三、发送 + 播放
# ============================================================

class GuitarSender:
    def __init__(self, coords, click_hold=0.02, page=None, *, hover=0.05, mode="chord"):
        self.coords = coords
        self.click_hold = pa.checked_number(click_hold, "扫弦按住时长")
        self.hover = max(MIN_HOVER, pa.checked_number(hover, "悬停延时", allow_zero=True))
        self.mode = mode
        self.page = int(validate_page(page, mode)) if page not in (None, "") else None
        self._kb = None
        self._window = None
        self._stop = threading.Event()

    def bind_window(self, data, page, hwnd, warn=print):
        """仅对已确认的窗口使用比例坐标。每次移动时重新读取客户区。"""
        if any(entry.get("relative") for entry in data["pages"].values()):
            self._window = (data, page, hwnd, warn)
            self._last_rect = False

    def _position(self, name):
        if self._window:
            data, page, hwnd, warn = self._window
            rect = client_rect(hwnd)
            if rect != self._last_rect:
                if not rect and warn:
                    warn("无法读取游戏客户区，改用已保存的绝对坐标。")
                self.coords = coords_for(data, page, self.mode, warn=None, rect=rect)
                self._last_rect = rect
        return self.coords.get(name)

    def _click(self, direction):
        down, up = ((MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP) if direction == "up"
                    else (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP))
        send_mouse(down)
        try:
            pa._sleep_until(time.perf_counter() + self.click_hold, self._stop)
        finally:
            send_mouse(up)

    def _tap(self, key, hold=FLIP_HOLD, gap=FLIP_GAP):
        """按一下键盘（R/T 翻页）。"""
        if self._kb is None:
            self._kb = pa.Sender()
        self._kb.key_down(key)
        try:
            self._stop.wait(hold)
        finally:
            self._kb.key_up(key)
        self._stop.wait(gap)

    def _switch_to(self, page, stop_evt, guard=None):
        """当前页 -> 目标页：往前按 T，往回按 R，差几页就按几次。"""
        target = int(validate_page(page, self.mode))
        if self.page is None:
            self.page = target
            return
        steps = target - self.page
        if steps == 0:
            return
        key = "T" if steps > 0 else "R"
        for _ in range(abs(steps)):
            if stop_evt.is_set():
                return
            if guard:
                guard()
                if stop_evt.is_set():
                    return
            self._tap(key)
            self.page += 1 if steps > 0 else -1

    def _verify_cursor(self, expected, action="扫弦"):
        try:
            x, y = cursor_pos()
        except OSError as exc:
            raise RuntimeError(f"无法读取实际光标位置，已停止{action}，未点击。") from exc
        if abs(x - expected[0]) > CURSOR_TOLERANCE or abs(y - expected[1]) > CURSOR_TOLERANCE:
            raise RuntimeError(f"光标偏移超过 {CURSOR_TOLERANCE} 像素：目标 {tuple(expected)}，"
                               f"实际 ({x}, {y})，已停止{action}，未点击。")

    def _strum_position(self, fallback):
        if self._window:
            data, page, hwnd, _warn = self._window
            rect = self._last_rect if self._last_rect is not False else client_rect(hwnd)
            slots = wheel_slots(data, page, rect)
            center = wheel_center(slots or ())
            if center:
                return center
        center = wheel_center(self.coords.values())
        return center or list(fallback)

    def play_events(self, events, speed, stop_evt, guard=None, on_progress=None):
        self._stop = stop_evt
        hover_until = None
        selected = None
        for _t, kind, val in pa.scheduled_events(
                events, speed, stop_evt, guard=guard, on_progress=on_progress):
            if kind == "move":
                pos = self._position(val)
                if not pos:
                    raise RuntimeError(f"「{val}」没有校准坐标，请先校准圆盘。")
                set_cursor(*pos)
                if stop_evt.is_set():
                    return
                if guard:
                    guard()
                    if stop_evt.is_set():
                        return
                self._verify_cursor(pos, "选区")
                if stop_evt.is_set():
                    return
                # 《异环》圆盘仅在左键点击扇区时静默切换和弦（悬停或右键均不会切换，也不会发声）。
                self._click("up")
                if stop_evt.is_set():
                    return
                strum = self._strum_position(pos)
                if list(strum) != list(pos):
                    set_cursor(*strum)
                selected = list(strum)
                hover_until = time.perf_counter() + self.hover
            elif kind == "switch":
                self._switch_to(val, stop_evt, guard)
            elif kind in ("down", "up"):
                # 同一和弦可能扫很多次。两次扫弦之间移动了窗口也要跟随到内圈中心。
                pos = self._position(val)
                if not pos:
                    raise RuntimeError(f"「{val}」没有校准坐标，请先校准圆盘。")
                strum = self._strum_position(pos)
                if self._window and list(strum) != selected:
                    set_cursor(*strum)
                    selected = list(strum)
                    hover_until = time.perf_counter() + self.hover
                # 系统翻页或移动可能比预定时间更慢。确保光标实际到达后仍有等待时间。
                if hover_until is not None:
                    pa._sleep_until(hover_until, stop_evt)
                    hover_until = None
                    if stop_evt.is_set():
                        return
                    if guard:
                        guard()
                        if stop_evt.is_set():
                            return
                    if self._window:
                        new_pos = self._position(val)
                        if not new_pos or self._strum_position(new_pos) != strum:
                            raise RuntimeError("悬停时游戏窗口已移动，已停止扫弦。")
                # 等待期间或同一扇区两次扫弦之间，用户或游戏都可能挪走光标。
                self._verify_cursor(strum, "扫弦")
                if stop_evt.is_set():
                    return
                self._click(kind)
            else:
                raise ValueError(f"未知圆盘动作：{kind}")


def show_events(events, limit=40, *, write=print):
    total = events[-1][0] if events else 0.0
    write(f"\n时间轴（前 {min(limit, len(events))} 个，共 {len(events)} 个，总长 {total:.2f}s）")
    for t, kind, val in events[:limit]:
        label = {"move": "移到", "down": "下扫", "up": "上扫", "switch": "翻页"}[kind]
        if kind == "switch":
            write(f"  {t:7.3f}s  {label}  第 {val} 页")
        else:
            write(f"  {t:7.3f}s  {label}  {val}")
    if len(events) > limit:
        write(f"  …… 后面还有 {len(events) - limit} 个动作")
    downs = sum(1 for _t, k, _v in events if k == "down")
    ups = sum(1 for _t, k, _v in events if k == "up")
    switches = sum(1 for _t, k, _v in events if k == "switch")
    line = f"\n下扫 {downs} 次，上扫 {ups} 次"
    if switches:
        line += f"，翻页 {switches} 次"
    write(line)


def self_test():
    sheet = parse_sheet("""
tempo 120
pattern D-DU-UDU
page 1
G:4
Em:2 C:2
D:4
""")
    events = build_events(sheet, hover=0.05)
    assert sheet.tempo == 120
    assert sheet.page == "1", sheet.page
    assert sheet.blocks == [("G", 4.0, "1"), ("Em", 2.0, "1"), ("C", 2.0, "1"), ("D", 4.0, "1")], sheet.blocks
    moves = [v for _t, k, v in events if k == "move"]
    assert moves == ["G", "Em", "C", "D"], moves
    downs = [t for t, k, _v in events if k == "down"]
    ups = [t for t, k, _v in events if k == "up"]
    # tempo=120 -> 1 拍 0.5s，一小节 2s，8 个槽位每槽 0.25s
    assert abs(downs[0] - 0.05) < 1e-6, downs[:3]
    # pattern[3] 是 U：0.75s（悬停只影响每块第一个音，这里不是）
    assert abs(ups[0] - 0.75) < 1e-6, ups[:3]
    # 半小节和弦只铺前 4 个槽位：D - D U
    em_hits = [t for t in downs if 2.0 <= t < 3.0]
    assert len(em_hits) == 2, em_hits
    # 第一小节 G 的 pattern D-DU-UDU：3 下扫 3 上扫，中间两个 '-' 不发声
    bar1 = [t for t, k, _v in events if k in ("down", "up") and t < 2.0]
    assert len(bar1) == 6, bar1
    # 换和弦的第一个音会后移 hover
    c_first = min(t for t, k, _v in events if k in ("down", "up") and 3.0 <= t < 3.3)
    assert abs(c_first - 3.05) < 1e-6, c_first

    # 模式 / 页面表
    fret_sheet = parse_sheet("mode fret\nV:4\n")
    assert fret_sheet.mode == "fret", fret_sheet.mode
    assert parse_sheet("mode chord\nG:4\n").mode == "chord"
    assert CHORD_PAGES["1"] == ["G", "Am", "Bm", "C", "D", "Em"], CHORD_PAGES["1"]
    assert CHORD_PAGES["4"] == ["G/B", "Am7/G", "D/F#", "F/A", "A", "Dm"]
    assert FRET_PAGES["1"] == ["I", "II", "III", "IV", "V", "VI"]
    assert FRET_PAGES["2"] == ["VII", "VIII", "IX", "X", "XI", "XII"]
    assert FRET_PAGES["5"] == ["Zero"] * 6

    # 跨页：page 2 那一块开始前要发一次 switch，且翻页在上一小节的音之后
    cross = parse_sheet("tempo 60\npattern D-DU-UDU\npage 1\nG:4\npage 2\nCmaj7:4\npage 1\nD:4\n")
    ev = build_events(cross, hover=0.05, switch_lead=0.45)
    switches = [(t, v) for t, k, v in ev if k == "switch"]
    assert [v for _t, v in switches] == ["2", "1"], switches
    assert abs(switches[0][0] - 3.56) < 1e-6, switches   # 上一小节最后一个音 3.5 + 0.06
    assert switches[1][0] < 8.0, switches
    cross_moves = [v for _t, k, v in ev if k == "move"]
    assert cross_moves == ["G", "Cmaj7", "D"], cross_moves
    # 第 2 页那一块的第一个音要在翻页和移动之后
    c2 = min(t for t, k, _v in ev if k in ("down", "up") and 4.0 <= t < 5.0)
    assert c2 > switches[0][0] + 0.2, (c2, switches[0][0])
    print("self-test OK：谱子解析 / 槽位 / 换和弦悬停延迟 / 模式与页表 / 跨页翻页 都正常")
    return True


def main(argv=None):
    cli_common.configure_utf8()
    try:
        return _main(argv)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"操作失败：{exc}")
        return 1


def _main(argv):
    ap = argparse.ArgumentParser(description="异环吉他自动弹奏（和弦 / 品格圆盘）", allow_abbrev=False)
    ap.add_argument("song", nargs="?", help="圆盘谱 .txt 或用于配和弦的 MIDI")
    ap.add_argument("--pattern", help="覆盖谱子里的 pattern，如 D-DU-UDU")
    ap.add_argument("--mode", choices=MODES, default=None,
                    help="chord=和弦模式，fret=品格模式（默认按谱子里的 mode，没有就 chord）")
    ap.add_argument("--page", help="游戏当前页，决定起始翻页次数。谱内每个名称仍须属于所声明的页。")
    ap.add_argument("--speed", type=float, default=1.0, help="整体速度倍率")
    ap.add_argument("--countdown", type=float, default=3.0, help="开始前倒计时秒数")
    ap.add_argument("--hover", type=float, default=0.05, help="换和弦点击选区并移回内圈后等待生效的秒数，默认 0.05")
    ap.add_argument("--switch-lead", type=float, default=0.45,
                    help="换页提前量：提前多少秒按 R/T，默认 0.45")
    ap.add_argument("--click-hold", type=float, default=0.02, help="鼠标按下保持秒数，默认 0.02")
    ap.add_argument("--window", default=None, help="前台窗口标题片段，实弹及测试必填，校准时可记录客户区相对位置")
    ap.add_argument("--ignore-focus", action="store_true", help="关闭标题与窗口锁定，有误点或误发按键风险")
    ap.add_argument("--dry-run", action="store_true", help="只打印时间轴，不动鼠标")
    ap.add_argument("--loop", action="store_true", help="循环播放，F12 停止")
    ap.add_argument("--limit", type=float, default=0.0, help="只弹开头 N 秒")
    ap.add_argument("--calibrate", nargs="+", metavar="ARG",
                    help="校准：--calibrate 页码 [名称...]，默认使用当前模式的页码表")
    ap.add_argument("--click-test", nargs="?", const="G", metavar="CHORD", help="选中某个和弦并下扫一次（默认 G）")
    ap.add_argument("--mapping", nargs="?", const="", metavar="PAGE", help="打印已校准的和弦坐标")
    ap.add_argument("--to-sheet", metavar="PATH",
                    help="导出 MIDI 和弦谱到 .txt，默认不覆盖；仅导出请加 --dry-run")
    ap.add_argument("--force", action="store_true", help="允许 --to-sheet 覆盖已有 .txt 文件")
    ap.add_argument("--self-test", action="store_true", help="跑内置逻辑自测")
    args = cli_common.parse_playback_args(ap, argv)
    is_midi = bool(args.song and args.song.lower().endswith((".mid", ".midi")))
    if args.force and args.to_sheet is None:
        raise ValueError("--force 只能与 --to-sheet 同用。")
    if args.to_sheet is not None and not is_midi:
        raise ValueError("--to-sheet 需要 .mid 或 .midi 输入文件。")
    if args.pattern is not None:
        validate_pattern(args.pattern)
    if args.page is not None and (args.mode or not args.song or is_midi):
        validate_page(args.page, args.mode or "chord")

    if args.self_test:
        return 0 if self_test() else 1

    if args.calibrate:
        page = args.calibrate[0]
        names = args.calibrate[1:] or None
        return calibrate(page, names, args.mode or "chord", window=None if args.ignore_focus else args.window)

    if args.mapping is not None:
        print_mapping(args.mapping or None, args.mode or "chord")
        return 0

    if args.click_test is not None:
        mode = args.mode or "chord"
        page = validate_page(args.page or "1", mode, args.click_test)
        data = load_chords()
        coords = coords_for(data, page, mode)
        if not coords:
            print("还没有校准坐标。先运行：python guitar_auto.py --calibrate 1")
            return 1
        if args.click_test not in coords:
            print(f"「{args.click_test}」不在这页的名字表里。已校准的名字：{', '.join(coords)}")
            return 1
        print(f"{args.countdown:g} 秒后选中「{args.click_test}」并下扫一次（F12 停止）")
        stop = threading.Event()
        pa.start_panic(stop)
        try:
            if not cli_common.countdown(args.countdown, stop, _beep):
                return 0
            events = [(0, "move", args.click_test), (0.2, "down", args.click_test)]
            target, guard = cli_common.playback_target(args)
            sender = GuitarSender(coords, mode=mode, click_hold=args.click_hold, hover=args.hover)
            sender.bind_window(data, page, target)
            sender.play_events(events, 1.0, stop, guard=guard)
            if stop.is_set():
                return 0
        except RuntimeError as e:
            print(f"失败：{e}")
            return 1
        finally:
            stop.set()
        print("完成。游戏里有声音就说明鼠标链路没问题。")
        return 0

    if not args.song:
        ap.print_help()
        return 2
    try:
        if is_midi:
            if (args.mode or "chord") == "fret":
                print("品格模式需要 .txt 品格谱（每页的歌是 I~XXIV 品格位置），MIDI 配不出来。")
                print("MIDI 可以选「和弦圆盘」（自动配和弦）或「钢琴键模式」。")
                return 1
            sheet, progression, text = midi_to_sheet(args.song, args.pattern or "D-DU-UDU")
            print("已从 MIDI 自动配和弦：" + "  ".join(progression[:32])
                  + ("  …" if len(progression) > 32 else ""))
        else:
            sheet = read_sheet(args.song, default_mode=args.mode or "chord")
    except Exception as e:
        print(f"读取谱子失败：{e}")
        return 1
    if args.pattern is not None:
        sheet.pattern = args.pattern
    if args.page is not None:
        sheet.page = args.page
    if args.mode and sheet.mode != args.mode:
        raise ValueError("曲谱模式与 --mode 不一致，请检查当前玩法。")
    if sheet.page is None:
        sheet.page = "1"

    def events_from(page):
        result = build_events(sheet, args.hover, args.switch_lead, start_page=page,
                              speed=args.speed, click_hold=args.click_hold)
        if args.limit:
            result = [e for e in result if e[0] <= args.limit]
            check_strums(result, args.speed)
        return result

    events = events_from(sheet.page)
    if args.to_sheet is not None:
        save_chord_sheet(args.song, args.to_sheet, text, force=args.force)
        print(f"和弦谱已保存：{args.to_sheet}")
    beats = sum(b for _n, b, _p in sheet.blocks)
    switches = sum(1 for _t, k, _v in events if k == "switch")
    extra = f"，含 {switches} 次翻页" if switches else ""
    print(f"谱子：{args.song}（{MODE_NAMES.get(sheet.mode, sheet.mode)}模式，起始第 {sheet.page} 页{extra}）")
    print(f"速度：{sheet.tempo:g} BPM，{beats:g} 拍，一段约 {beats * 60 / sheet.tempo:.1f}s；"
          f"pattern={sheet.pattern!r}")
    show_events(events)

    if args.dry_run:
        print("\n（--dry-run：预览模式未移动鼠标）")
        return 0

    data = load_chords()
    coords = coords_for(data, sheet.page, sheet.mode)
    if not coords:
        print("还没有校准坐标。先运行：python guitar_auto.py --calibrate " + str(sheet.page))
        return 1
    missing = sorted({v for _t, k, v in events if k == "move"} - set(coords))
    if missing:
        print(f"\n这些名字还没校准：{', '.join(missing)}")
        print(f"先运行：python guitar_auto.py --calibrate {sheet.page} --mode {sheet.mode}")
        return 1

    print(f"\n{args.countdown:g} 秒后开始，请把游戏窗口切到前台（F12 停止）")
    stop = threading.Event()
    pa.start_panic(stop)
    try:
        if not cli_common.countdown(args.countdown, stop):
            return 0
        target, guard = cli_common.playback_target(args)
        sender = GuitarSender(coords, click_hold=args.click_hold, page=sheet.page,
                              hover=args.hover, mode=sheet.mode)
        sender.bind_window(data, sheet.page, target)
        while not stop.is_set():
            sender.play_events(events, args.speed, stop, guard=guard)
            if not args.loop or stop.is_set():
                break
            events = events_from(sender.page)
            print("循环中…（F12 停止）")
    except RuntimeError as e:
        print(f"\n{e}")
        return 1
    except KeyboardInterrupt:
        print("\n已中断")
    finally:
        stop.set()
    print("结束。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
