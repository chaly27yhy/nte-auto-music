# -*- coding: utf-8 -*-
"""《异环》吉他自动弹奏（鼠标选和弦/品格 + 扫弦）。

圆盘操作：
  - 把鼠标移到右侧圆盘的某个和弦扇区上，即选中该和弦；
  - 鼠标左键 = 上扫音，鼠标右键 = 下扫音；
  - R / T 翻页，V 换音色（清音/失真），Z 切模式（和弦 / 品格）。

本模块支持两种圆盘模式，钢琴键模式见 guitar_keys.py。
  和弦模式：4 页，每页 6 个和弦（第 1 页为 G/Am/Bm/C/D/Em）。
  品格模式：5 页，每页 6 个品格（I~VI、VII~XII、XIII~XVIII、XIX~XXIV、Zero）。
  两种模式的圆盘位置相同，校准过一次，切模式后同一个位置可以直接用。

程序按时间轴移动鼠标并扫弦。

用法：
  python guitar_auto.py --calibrate 1              # 第一次用：校准第 1 页（和弦模式）
  python guitar_auto.py --calibrate 1 --mode fret  # 品格模式第 1 页（位置相同可跳过）
  python guitar_auto.py --click-test G             # 测一下：选中 G 并下扫一次
  python guitar_auto.py songs/example.txt --dry-run     # 看时间轴，不动鼠标
  python guitar_auto.py songs/example.txt               # 实际演奏（3 秒倒计时，F12 急停）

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
import json
import math
import os
import re
import struct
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
    """按真实像素工作：高分屏上不声明 DPI 感知的话，坐标/截图会被虚拟化成一半。"""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
    except Exception:
        pass


_enable_dpi_awareness()


def resolve_chords_file():
    """源码优先读取本机副本，便携版只使用 EXE 旁的配置或用户目录。"""
    folder = os.path.join(pa.app_root(), "guitar")
    portable = os.path.join(folder, "chords.json")
    local = os.path.join(folder, "chords.local.json")
    if not getattr(sys, "frozen", False) and os.path.isfile(local):
        portable = local
    fallback = os.path.join(pa.default_state_dir(), "chords.json")
    if not os.access(folder, os.W_OK):
        return fallback
    if os.path.exists(portable) and not os.access(portable, os.W_OK):
        return fallback
    # Windows 的 os.access 不一定反映 ACL。已有回退数据时，确认能写
    # 同目录临时文件和目标文件，避免重启后又读到只读的初始配置。
    if os.path.isfile(fallback):
        try:
            with tempfile.NamedTemporaryFile(dir=folder, prefix=".nte_", suffix=".tmp"):
                pass
            if os.path.isfile(portable):
                with open(portable, "r+b"):
                    pass
        except OSError:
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


def cursor_pos():
    pt = _POINT()
    if not USER32.GetCursorPos(ctypes.byref(pt)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pt.x, pt.y


def set_cursor(x, y):
    """把鼠标挪到屏幕坐标 (x, y)。

    优先用 SendInput 绝对移动：这样游戏收到的是真正的鼠标输入事件，
    悬停高亮才会跟着变；被系统忽略时退回 SetCursorPos。
    """
    x, y = int(x), int(y)
    vx = USER32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vy = USER32.GetSystemMetrics(77)
    vw = USER32.GetSystemMetrics(78)
    vh = USER32.GetSystemMetrics(79)
    nx = int(round((x - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((y - vy) * 65535 / max(1, vh - 1)))
    inp = pa.INPUT()
    inp.type = 0
    inp.mi = pa._MOUSEINPUT(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0)
    USER32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(pa.INPUT))

    px, py = cursor_pos()
    if abs(px - x) <= 2 and abs(py - y) <= 2:
        return
    if not USER32.SetCursorPos(x, y):
        raise RuntimeError(
            f"移动鼠标到 ({x}, {y}) 失败：系统拒绝了鼠标输入。"
            "请用普通权限（不要用管理员/受限沙箱）运行，并确认没有别的程序锁定鼠标。"
        )
    px, py = cursor_pos()
    if abs(px - x) > 2 or abs(py - y) > 2:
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


def parse_sheet(text):
    """解析和弦谱文本。坏行直接报错，免得弹到一半才发现。"""
    sheet = Sheet()
    cur_page = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        # 注释始于行首或空白后的 #，保留 D/F# 等和弦中的升号。
        line = re.split(r"(?<!\S)#", raw, maxsplit=1)[0].strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith(("tempo", "bpm")):
            sheet.tempo = float(line.replace("=", " ").split()[-1])
        elif low.startswith("pattern"):
            sheet.pattern = line.replace("=", " ").split()[-1].strip()
        elif low.startswith("page"):
            value = line.replace("=", " ").split()[-1].strip()
            if sheet.page is None:
                sheet.page = value   # 第一条 page：开始弹时游戏停在这一页
            cur_page = value
        elif low.startswith("mode"):
            value = line.replace("=", " ").split()[-1].strip().lower()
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
                if beats <= 0:
                    raise ValueError(f"第 {lineno} 行拍数必须大于 0：{token!r}")
                sheet.blocks.append((name.strip(), beats, cur_page or sheet.page or "1"))
    if not sheet.blocks:
        raise ValueError("谱子里没有和弦")
    if not sheet.pattern:
        raise ValueError("pattern 不能为空")
    return sheet


def read_sheet(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return parse_sheet(f.read())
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


def _midi_tempo(path):
    """读 MIDI 的第一个 tempo（BPM）；读不到按 120。"""
    with open(path, "rb") as src:
        data = src.read()
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("不是有效的 MIDI 文件")
    _fmt, ntrk, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise ValueError("暂不支持 SMPTE 时间格式的 MIDI")
    pos = 14
    tracks = []
    while pos + 8 <= len(data) and len(tracks) < ntrk:
        chunk = data[pos:pos + 4]
        ln = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        pos += 8
        if chunk == b"MTrk":
            tracks.append(data[pos:pos + ln])
        pos += ln
    tempos = []
    for buf in tracks:
        try:
            events = pa._track_events(buf)
        except Exception:
            continue
        for tick, kind, a, b, _c in events:
            if kind == "meta" and a == 0x51 and len(b) == 3:
                tempos.append((tick, (b[0] << 16) | (b[1] << 8) | b[2]))
    if not tempos:
        return 120.0
    tempos.sort()
    return round(60_000_000.0 / tempos[0][1], 3)


def _best_chord(weights, bass_pc=None):
    """weights: {音级: 权重}，返回最像的圆盘和弦名。"""
    total = sum(weights.values())
    if total <= 0:
        return None
    best_name, best_score = None, -9.0
    for name, tones in CHORD_TONES.items():
        tones = set(tones)
        inside = sum(w for pc, w in weights.items() if pc in tones)
        if inside < total * 0.4:
            continue
        outside = total - inside
        score = inside / total - 0.55 * outside / total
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
    notes = pa.read_midi(path)
    if not notes:
        raise ValueError("MIDI 里没有音符")
    bpm = _midi_tempo(path)
    bar = beats_per_bar * 60.0 / bpm
    end_t = max(s + d for s, d, _m in notes)
    nbars = max(1, int(math.ceil(end_t / bar - 1e-6)))
    progression = []
    prev = None
    # read_midi 按起音时间排序。跨小节的长音保留到结束，新音只入队一次。
    active = []
    index = 0
    for b in range(nbars):
        b0, b1 = b * bar, (b + 1) * bar
        active = [note for note in active if note[0] + note[1] > b0]
        while index < len(notes) and notes[index][0] < b1:
            active.append(notes[index])
            index += 1
        weights = {}
        lowest = None
        for s, d, m in active:
            ov = min(s + d, b1) - max(s, b0)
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


def build_events(sheet, hover=0.05, switch_lead=0.45, start_page=None):
    """和弦谱 -> [(秒, 类型, 值)]，类型：move / down / up / switch（翻页）。

    start_page：开始弹时游戏停在哪一页（默认取谱子第一条 page / 第一块所在页）。
    """
    beat = 60.0 / sheet.tempo
    slot = 4.0 * beat / len(sheet.pattern)  # pattern 默认按一小节 4 拍铺
    events = []
    t = 0.0
    last = None
    last_strum = None
    cur_page = str(start_page) if start_page not in (None, "") else None
    for name, beats, page in sheet.blocks:
        page = str(page)
        dur = beats * beat
        switch_t = None

        if cur_page is None:
            cur_page = page          # 开始弹时游戏就停在第一块所在的页
        elif page != cur_page:
            # 翻页要赶在上一小节最后一个音之后、下一小节第一个音之前
            switch_t = t - switch_lead
            if last_strum is not None:
                switch_t = max(switch_t, last_strum + 0.06)
            switch_t = max(0.0, min(switch_t, t + 0.2))
            events.append((switch_t, "switch", page))
            cur_page = page

        move_t = max(0.0, t - hover * 0.5)
        if switch_t is not None:
            move_t = max(move_t, switch_t + 0.12)  # 等翻页动画结束再移过去选和弦
        if name != last:
            events.append((move_t, "move", name))
            last = name

        n = int(round(dur / slot))
        for j in range(n):
            ch = sheet.pattern[j % len(sheet.pattern)].upper()
            if ch not in ("D", "U"):
                continue
            ts = t + j * slot
            if ts > t + dur - 1e-9:
                break
            if j == 0:
                ts += hover  # 换和弦后的第一下稍等，确保悬停生效
            if switch_t is not None:
                ts = max(ts, move_t + 0.15)
            events.append((ts, "down" if ch == "D" else "up", name))
            last_strum = ts if last_strum is None else max(ts, last_strum)
        t += dur
    events.sort(key=lambda e: e[0])
    return events


# ============================================================
# 二、和弦坐标（校准结果）
# ============================================================

def _pixel_pair(value):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value)


def _validate_screen(screen):
    if screen is not None and (not _pixel_pair(screen) or min(screen) <= 0):
        raise ValueError(f"校准文件的屏幕分辨率无效：{CHORDS_FILE}")


def load_chords():
    """只读取实际校准文件。首次运行或删除后保持空页，不自动套用示例。"""
    if not os.path.isfile(CHORDS_FILE):
        return {"pages": {}}
    with open(CHORDS_FILE, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("pages", {}), dict):
        raise ValueError(f"校准文件格式错误：{CHORDS_FILE}")
    data.setdefault("pages", {})
    _validate_screen(data.get("screen"))

    # 旧格式 {页码: {名字: [x,y]}} -> 新格式 {页码: {"names": [...], "pos": [[x,y] x6]}}
    for key, val in list(data["pages"].items()):
        if not isinstance(val, dict):
            raise ValueError(f"校准文件第 {key} 页格式错误：{CHORDS_FILE}")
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
        _validate_screen(val.get("screen"))
        slots = val["pos"]
        if (not isinstance(slots, list) or len(slots) > len(WHEEL_ORDER)
                or any(xy is not None and not _pixel_pair(xy) for xy in slots)):
            raise ValueError(f"校准文件第 {key} 页坐标无效：{CHORDS_FILE}")
    return data


def save_chords(data):
    global CHORDS_FILE
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fallback = os.path.join(pa.default_state_dir(), "chords.json")
    target = CHORDS_FILE
    # 旧源码配置仍可读取。首次保存时写入已忽略的副本，保留受版本控制的空页。
    folder = os.path.join(pa.app_root(), "guitar")
    if not getattr(sys, "frozen", False) and target == os.path.join(folder, "chords.json"):
        target = os.path.join(folder, "chords.local.json")
    if target != fallback:
        try:
            pa.write_text_atomic(target, text)
            CHORDS_FILE = target
            return
        except OSError:
            # 探测后权限也可能变化，只有成功写入后才切换读取路径。
            pass
    os.makedirs(os.path.dirname(fallback), exist_ok=True)
    pa.write_text_atomic(fallback, text)
    CHORDS_FILE = fallback


def page_slots(data, page):
    entry = data.get("pages", {}).get(str(page))
    if not entry:
        return None
    return entry.get("pos")


def calibrated_pages(data):
    return [p for p in data.get("pages", {}) if any(page_slots(data, p) or ())]


def _coordinate_sources(data, page, requested):
    """让实弹和校准警告使用同一套跨页回退规则。"""
    pages = calibrated_pages(data)
    if not pages:
        return {}
    fallback = str(page) if str(page) in pages else pages[0]
    return {str(p): str(p) if str(p) in pages else fallback for p in requested}


def coords_for(data, page, mode="chord", warn=print):
    """模式 -> {名字: (x, y)}。

    圆盘 6 个扇区的位置和页码、模式都无关（换页只是换名字表），
    所以拿任意一页校准好的坐标，就能给所有页的名字定位：
    跨页谱子里同一个 coords 字典要能同时查到第 1 页和第 2 页的和弦。
    """
    table = FRET_PAGES if mode == "fret" else CHORD_PAGES
    sources = _coordinate_sources(data, page, table)
    source = sources.get(str(page))
    if source and str(page) != source and warn:
        warn(f"注意：第 {page} 页还没校准，先用第 {source} 页的坐标兜底（位置可能不对）。")
    merged = {}
    for pkey, source in sources.items():
        for name, xy in zip(table[pkey], page_slots(data, source)):
            if xy:
                merged.setdefault(name, xy)
    return merged


def screen_size():
    return [USER32.GetSystemMetrics(0), USER32.GetSystemMetrics(1)]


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
    sources = _coordinate_sources(data, page, used_pages)
    for source in sorted(set(sources.values())):
        saved = data["pages"][source].get("screen") or data.get("screen")
        if saved and current != saved:
            warnings.append(f"当前屏幕分辨率 {current[0]}×{current[1]} 与第 {source} 页校准时的 "
                            f"{saved[0]}×{saved[1]} 不一致。")
        for a, b in duplicate_slots(page_slots(data, source)):
            warnings.append(f"第 {source} 页「{WHEEL_ORDER[a]}」和「{WHEEL_ORDER[b]}」坐标重复。")
    return warnings


def _beep(freq=880, ms=120):
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:
        pass


def calibrate(page, names=None, mode="chord"):
    labels = page_table(page, mode)
    if not names:
        if not labels:
            print(f"第 {page} 页没有内置名字表，请把 6 个名字按“上→右上→右下→下→左下→左上”顺序写出来。")
            return 1
        names = labels
    data = load_chords()
    page_key = str(page)
    entry = data["pages"].setdefault(page_key, {"names": [], "pos": [None] * 6})
    entry["names"] = list(names)
    entry.setdefault("pos", [None] * 6)
    if len(entry["pos"]) < 6:
        entry["pos"] += [None] * (6 - len(entry["pos"]))

    print(f"校准第 {page_key} 页（{MODE_NAMES.get(mode, mode)}模式）：进游戏、打开吉他界面。")
    print("扇区顺序：上方 → 右上 → 右下 → 下方 → 左下 → 左上。")
    print("每个 3 秒倒计时（有滴滴声），'叮' 一声时记录当前位置。")
    for i, name in enumerate(names):
        sector = WHEEL_ORDER[i] if i < len(WHEEL_ORDER) else f"第 {i + 1} 个"
        print(f"\n  >>> 现在把鼠标移到【{sector}】的「{name}」扇区，别动")
        for k in (3, 2, 1):
            print(f"      {k}…", end="", flush=True)
            _beep(440, 60)
            time.sleep(1)
        x, y = cursor_pos()
        _beep()
        entry["pos"][i] = [x, y]
        print(f"  [OK] 「{name}」= ({x}, {y})")
        time.sleep(0.8)
    # 旧文件只记录最近一次校准的分辨率。重校一页时保留其他页原有的尺寸。
    if data.get("screen"):
        for saved_page in data["pages"].values():
            saved_page.setdefault("screen", data["screen"])
    entry["screen"] = data["screen"] = screen_size()
    save_chords(data)

    print(f"\n已保存到 {CHORDS_FILE}（屏幕 {data['screen'][0]}x{data['screen'][1]}）")
    for a, b in duplicate_slots(entry["pos"]):
        print(f"警告：「{WHEEL_ORDER[a]}」和「{WHEEL_ORDER[b]}」坐标重复，建议重新校准。")
    print("提示：换分辨率/窗口大小需要重新校准；建议用窗口化或无边框窗口校准。")


def _print_table(mode, page=None):
    table = FRET_PAGES if mode == "fret" else CHORD_PAGES
    title = MODE_NAMES.get(mode, mode)
    for pkey in sorted(table, key=int):
        mark = " ←" if page is not None and str(page) == pkey else ""
        print(f"\n第 {pkey} 页{mark}（{title}模式）")
        for sector, name in zip(WHEEL_ORDER, table[pkey]):
            print(f"  {sector:<3} {name}")


def print_mapping(page=None, mode="chord"):
    data = load_chords()
    if not calibrated_pages(data):
        print("还没有校准坐标。下面是游戏里的圆盘布局，校准前先对照一下：")
        _print_table(mode, page)
        if getattr(sys, "frozen", False):
            print("\n请将游戏和工具的页码对齐，再点击「校准本页」。")
        else:
            print("\n校准命令：python guitar_auto.py --calibrate 1")
        print("（两种模式共用坐标，校准一次即可。）")
        return
    if data.get("screen"):
        print(f"最近一次校准的屏幕：{data['screen'][0]}x{data['screen'][1]}")
    print(f"\n圆盘布局（{MODE_NAMES.get(mode, mode)}模式，扇区按 上→右上→右下→下→左下→左上）：")
    _print_table(mode, page)
    print("\n已校准坐标：")
    for pkey, entry in data["pages"].items():
        if not isinstance(entry, dict):
            continue
        labels = page_table(pkey, mode) or entry.get("names") or []
        pos = entry.get("pos") or []
        print(f"  第 {pkey} 页：" + "  ".join(
            f"{name}={tuple(pos[i]) if i < len(pos) and pos[i] else '未校准'}"
            for i, name in enumerate(labels)
        ))


# ============================================================
# 三、发送 + 播放
# ============================================================

class GuitarSender:
    def __init__(self, coords, click_hold=0.02, page=None):
        self.coords = coords
        self.click_hold = click_hold
        self.page = int(page) if page not in (None, "") else None
        self._kb = None

    def _click(self, direction):
        down, up = ((MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP) if direction == "up"
                    else (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP))
        send_mouse(down)
        try:
            time.sleep(self.click_hold)
        finally:
            send_mouse(up)

    def _tap(self, key, hold=0.05, gap=0.14):
        """按一下键盘（R/T 翻页）。"""
        if self._kb is None:
            self._kb = pa.Sender()
        self._kb.key_down(key)
        try:
            time.sleep(hold)
        finally:
            self._kb.key_up(key)
        time.sleep(gap)

    def _switch_to(self, page, stop_evt):
        """当前页 -> 目标页：往前按 T，往回按 R，差几页就按几次。"""
        target = int(page)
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
            self._tap(key)
            self.page += 1 if steps > 0 else -1

    def play_events(self, events, speed, stop_evt, guard=None, on_progress=None):
        for _t, kind, val in pa.scheduled_events(
                events, speed, stop_evt, guard=guard, on_progress=on_progress):
            if kind == "move":
                pos = self.coords.get(val)
                if not pos:
                    raise RuntimeError(f"和弦「{val}」没有校准坐标，先运行 --calibrate")
                set_cursor(*pos)
            elif kind == "switch":
                self._switch_to(val, stop_evt)
            else:
                self._click("down" if kind == "down" else "up")


def show_events(events, limit=40):
    total = events[-1][0] if events else 0.0
    print(f"\n时间轴（前 {min(limit, len(events))} 个，共 {len(events)} 个，总长 {total:.2f}s）")
    for t, kind, val in events[:limit]:
        label = {"move": "移到", "down": "下扫", "up": "上扫", "switch": "翻页"}[kind]
        if kind == "switch":
            print(f"  {t:7.3f}s  {label}  第 {val} 页")
        else:
            print(f"  {t:7.3f}s  {label}  {val}")
    if len(events) > limit:
        print(f"  …… 后面还有 {len(events) - limit} 个动作")
    downs = sum(1 for _t, k, _v in events if k == "down")
    ups = sum(1 for _t, k, _v in events if k == "up")
    switches = sum(1 for _t, k, _v in events if k == "switch")
    line = f"\n下扫 {downs} 次，上扫 {ups} 次"
    if switches:
        line += f"，翻页 {switches} 次"
    print(line)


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
    ap = argparse.ArgumentParser(description="异环吉他自动弹奏（和弦 / 品格圆盘）")
    ap.add_argument("song", nargs="?", help="圆盘谱 .txt 或用于配和弦的 MIDI")
    ap.add_argument("--pattern", help="覆盖谱子里的 pattern，如 D-DU-UDU")
    ap.add_argument("--mode", choices=MODES, default=None,
                    help="chord=和弦模式，fret=品格模式（默认按谱子里的 mode，没有就 chord）")
    ap.add_argument("--page", help="用哪一页的校准数据（覆盖谱子里的 page）")
    ap.add_argument("--speed", type=float, default=1.0, help="整体速度倍率")
    ap.add_argument("--countdown", type=float, default=3.0, help="开始前倒计时秒数")
    ap.add_argument("--hover", type=float, default=0.05, help="换和弦后等悬停生效的秒数，默认 0.05")
    ap.add_argument("--switch-lead", type=float, default=0.45,
                    help="换页提前量：提前多少秒按 R/T，默认 0.45")
    ap.add_argument("--click-hold", type=float, default=0.02, help="鼠标按下保持秒数，默认 0.02")
    ap.add_argument("--window", default=None, help="前台窗口标题包含这个子串才弹")
    ap.add_argument("--ignore-focus", action="store_true", help="不检查前台窗口")
    ap.add_argument("--dry-run", action="store_true", help="只打印时间轴，不动鼠标")
    ap.add_argument("--loop", action="store_true", help="循环播放，F12 停止")
    ap.add_argument("--limit", type=float, default=0.0, help="只弹开头 N 秒")
    ap.add_argument("--calibrate", nargs="+", metavar="ARG",
                    help="校准：--calibrate 页码 [名称...]，默认使用当前模式的页码表")
    ap.add_argument("--click-test", metavar="CHORD", help="测试：选中某个和弦并下扫一次")
    ap.add_argument("--mapping", nargs="?", const="", metavar="PAGE", help="打印已校准的和弦坐标")
    ap.add_argument("--to-sheet", metavar="PATH",
                    help="把 MIDI 自动配出的和弦保存成曲谱文本（也可只看不弹）")
    ap.add_argument("--self-test", action="store_true", help="跑内置逻辑自测")
    args = cli_common.parse_playback_args(ap, argv)

    if args.self_test:
        return 0 if self_test() else 1

    if args.calibrate:
        page = args.calibrate[0]
        names = args.calibrate[1:] or None
        return calibrate(page, names, args.mode or "chord")

    if args.mapping is not None:
        print_mapping(args.mapping or None, args.mode or "chord")
        return 0

    if args.click_test:
        data = load_chords()
        coords = coords_for(data, args.page or "1", args.mode or "chord")
        if not coords:
            print("还没有校准坐标。先运行：python guitar_auto.py --calibrate 1")
            return 1
        if args.click_test not in coords:
            print(f"「{args.click_test}」不在这页的名字表里。已校准的名字：{', '.join(coords)}")
            return 1
        print(f"3 秒后选中「{args.click_test}」并下扫一次（F12 停止）")
        stop = threading.Event()
        pa.start_panic(stop)
        try:
            if not cli_common.countdown(3, stop, _beep):
                return 0
            events = [(0, "move", args.click_test), (0.2, "down", args.click_test)]
            GuitarSender(coords).play_events(events, 1.0, stop, guard=pa._focus_guard(args))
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
    is_midi = args.song.lower().endswith((".mid", ".midi"))
    try:
        if is_midi:
            if (args.mode or "chord") == "fret":
                print("品格模式需要 .txt 品格谱（每页的歌是 I~XXIV 品格位置），MIDI 配不出来。")
                print("MIDI 可以选「和弦圆盘」（自动配和弦）或「钢琴键模式」。")
                return 1
            sheet, progression, text = midi_to_sheet(args.song, args.pattern or "D-DU-UDU")
            print("已从 MIDI 自动配和弦：" + "  ".join(progression[:32])
                  + ("  …" if len(progression) > 32 else ""))
            if args.to_sheet:
                if os.path.exists(args.to_sheet) and os.path.samefile(args.song, args.to_sheet):
                    raise ValueError("不能覆盖原 MIDI 文件。")
                pa.write_text_atomic(args.to_sheet, text)
                print(f"和弦谱已保存：{args.to_sheet}")
        else:
            sheet = read_sheet(args.song)
    except Exception as e:
        print(f"读取谱子失败：{e}")
        return 1
    if args.pattern:
        sheet.pattern = args.pattern
    if args.page is not None:
        sheet.page = args.page
    if args.mode:
        sheet.mode = args.mode
    if sheet.page is None:
        sheet.page = "1"

    def events_from(page):
        result = build_events(sheet, args.hover, args.switch_lead, start_page=page)
        if args.limit:
            result = [e for e in result if e[0] <= args.limit] or result[:1]
        return result

    events = events_from(sheet.page)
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

    print(f"\n{args.countdown:.0f} 秒后开始，请把游戏窗口切到前台（F12 停止）")
    stop = threading.Event()
    pa.start_panic(stop)
    try:
        if not cli_common.countdown(args.countdown, stop):
            return 0
        guard = pa._focus_guard(args)
        sender = GuitarSender(coords, click_hold=args.click_hold, page=sheet.page or "1")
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
