#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
《异环》钢琴自动弹奏（Windows）

钢琴键位：
    高音: 1 2 3 4 5 6 7 = Q W E R T Y U
    中音: 1 2 3 4 5 6 7 = A S D F G H J
    低音: 1 2 3 4 5 6 7 = Z X C V B N M
    按住 Shift = 升半音；按住 Ctrl = 降半音
    中音 #1 = Shift+A    b3 = Ctrl+D    #4 = Shift+F    #5 = Shift+G    b7 = Ctrl+J

读取 MIDI（.mid / .midi）或简谱文本（.txt），按时间轴模拟按键。

常用：
    python piano_auto.py song.mid --dry-run     # 只看时间轴，不按键
    python piano_auto.py song.mid               # 真正开始弹（先切到游戏窗口）
    python piano_auto.py --mapping              # 打印键位表
    python piano_auto.py --self-test            # 游戏里试一段音阶
    python piano_auto.py --probe 12             # 诊断：看游戏窗口的标题/进程/管理员状态
    python piano_auto.py song.mid --post        # 兼容模式（窗口消息）
    python gui.py                               # 图形界面（或双击 启动界面.bat）

注意：F12 随时急停；游戏窗口需要在前台；本程序是模拟键盘输入（SendInput），
      有被反作弊判定的风险，详见 README。
"""

from __future__ import annotations

import argparse
import bisect
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import random
import re
import struct
import sys
import tempfile
import threading
import time
from functools import lru_cache

if __package__:
    from . import cli_common
else:
    import cli_common


def format_duration(seconds: float) -> str:
    """以整秒显示时长，分钟累计，不在一小时处归零。"""
    whole = max(0, int(seconds)) if math.isfinite(seconds) else 0
    minutes, seconds = divmod(whole, 60)
    return f"{minutes:02d}:{seconds:02d}"


def app_root() -> str:
    """源码根目录或便携版 EXE 所在目录，不依赖启动时的工作目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir(*parts: str) -> str:
    """优先使用用户可见的曲谱目录，只有整目录缺失时才查找包内副本。"""
    external = os.path.join(app_root(), *parts)
    bundle = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and bundle and not os.path.isdir(external):
        internal = os.path.join(bundle, *parts)
        if os.path.isdir(internal):
            return internal
    return external


def default_state_dir() -> str:
    """仅返回用户状态目录，首次写入时再创建。"""
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local:
        return os.path.join(local, "nte-auto-music")
    return os.path.expanduser("~/.nte-auto-music")


def _unique_paths(paths, limit):
    result, seen = [], set()
    for path in paths:
        if len(result) >= limit:
            break
        if not isinstance(path, str) or not path.strip() or "\0" in path:
            continue
        path = os.path.abspath(os.path.expanduser(path))
        key = os.path.normcase(path)
        if key not in seen:
            result.append(path)
            seen.add(key)
    return result


def load_recent_scores(store_path: str, limit: int = 10) -> list[str]:
    """读取最近曲谱。不存在或损坏的记录视为空列表，文件可用性由界面检查。"""
    try:
        with open(store_path, encoding="utf-8-sig") as src:
            data = json.load(src)
    except (OSError, ValueError, RecursionError):
        return []
    return _unique_paths(data, limit) if isinstance(data, list) else []


def record_recent_score(store_path: str, score_path: str, limit: int = 10) -> list[str]:
    """按最近使用顺序保存路径。"""
    recent = load_recent_scores(store_path, limit)
    paths = _unique_paths([os.fspath(score_path)] + recent, limit)
    os.makedirs(os.path.dirname(os.path.abspath(store_path)), exist_ok=True)
    write_text_atomic(store_path, json.dumps(paths, ensure_ascii=False, indent=2) + "\n")
    return paths


def write_text_atomic(path, text):
    """同目录写完并关闭临时文件后再替换目标，避免失败时截断已有内容。"""
    folder = os.path.dirname(os.path.abspath(path))
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=folder,
        prefix=".nte_", suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


# ============================================================
# 一、键位映射
# ============================================================

LETTERS = {
    0: "ZXCVBNM",   # 低音
    1: "ASDFGHJ",   # 中音
    2: "QWERTYU",   # 高音
}
ROW_NAMES = ("低音", "中音", "高音")

NATURAL_SEMI = {1: 0, 2: 2, 3: 4, 4: 5, 5: 7, 6: 9, 7: 11}   # 简谱级数 -> 半音
SEMI_LABEL = ("1", "#1", "2", "b3", "3", "4", "#4", "5", "#5", "6", "b7", "7")

# 半音(0=do) -> (要按住的修饰键, 用哪个自然音级)
# 界面上标注的是 #1 / b3 / #4 / #5 / b7，这里就按界面标注来组合
SEMI_TABLE = {
    0: (None, 1),       # 1
    1: ("shift", 1),    # #1 = Shift + 1
    2: (None, 2),       # 2
    3: ("ctrl", 3),     # b3 = Ctrl + 3
    4: (None, 3),       # 3
    5: (None, 4),       # 4
    6: ("shift", 4),    # #4 = Shift + 4
    7: (None, 5),       # 5
    8: ("shift", 5),    # #5 = Shift + 5
    9: (None, 6),       # 6
    10: ("ctrl", 7),    # b7 = Ctrl + 7
    11: (None, 7),      # 7
}
MOD_PREFIX = {None: "", "shift": "Shift+", "ctrl": "Ctrl+"}

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def midi_name(m: int) -> str:
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def key_for(midi: int, base: int):
    """绝对音高 -> (键盘字符, 修饰键)"""
    off = midi - base
    row, semi = divmod(off, 12)
    mod, deg = SEMI_TABLE[semi]
    return LETTERS[row][deg - 1], mod


def fit_range(midi: int, base: int) -> int:
    """超出 3 个八度的音符按八度折叠进音域，保持音名不变"""
    top = base + 35
    while midi < base:
        midi += 12
    while midi > top:
        midi -= 12
    return midi


def best_base(timeline, near=48):
    """在几个八度里挑一个「低音 1」的位置，让最多音符落在键盘音域内。

    键盘是 3 个八度（base ~ base+35）。下载的 MIDI 常常整体偏高或偏低，
    选对八度能少折叠很多音，旋律轮廓也更接近原曲。
    """
    best, best_score = near, None
    for cand in range(24, 73, 12):
        n = sum(1 for _t, _d, m in timeline if cand <= m <= cand + 35)
        # 折叠数相同时，优先离当前 base 近的，避免整首都搬走
        score = (n, -abs(cand - near))
        if best_score is None or score > best_score:
            best, best_score = cand, score
    return best


def thin_chords(timeline, max_notes):
    """同一时刻音太多时只保留最高的 N 个（旋律通常在最高声部）。

    游戏钢琴一次按十几键容易糊、也更容易漏音；流行歌 MIDI 的
    伴奏/低音轨往往能占掉大半按键，只留最高 N 个通常反而更清晰。
    """
    if not max_notes or max_notes <= 0:
        return timeline
    groups = {}
    for t, d, m in timeline:
        groups.setdefault(round(t, 3), []).append((t, d, m))
    out = []
    for _key, group in groups.items():
        group.sort(key=lambda x: x[2], reverse=True)
        out.extend(group[:max_notes])
    out.sort(key=lambda x: x[0])
    return out


# ============================================================
# 二、MIDI 读取（自己解析，不依赖第三方库）
# ============================================================

def _vlq(buf, i):
    val = 0
    for _ in range(5):
        b = buf[i]
        i += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            return val, i
    raise ValueError("MIDI 数据损坏（VLQ 过长）")


def _track_events(buf):
    """把一条 MTrk 轨道解析成 (tick, kind, a, b, c) 事件流"""
    i = 0
    tick = 0
    running = 0
    n = len(buf)
    out = []
    while i < n:
        delta, i = _vlq(buf, i)
        tick += delta
        if i >= n:
            break
        b = buf[i]
        if b & 0x80:
            running = b
            i += 1
        status = running
        if status == 0xFF:                 # meta
            mtype = buf[i]
            i += 1
            ln, i = _vlq(buf, i)
            out.append((tick, "meta", mtype, buf[i:i + ln], None))
            i += ln
            continue
        if status in (0xF0, 0xF7):         # sysex，跳过
            ln, i = _vlq(buf, i)
            i += ln
            continue
        hi = status & 0xF0
        ch = status & 0x0F
        if hi in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
            data = buf[i:i + 2]
            i += 2
        elif hi in (0xC0, 0xD0):
            data = buf[i:i + 1]
            i += 1
        else:
            raise ValueError(f"未知 MIDI 状态字节 0x{status:02X}")
        out.append((tick, "chan", hi, ch, data))
    return out


def _tempo_fn(division, tempos):
    """tick -> 秒。tempos 是 [(tick, 微秒/四分音符), ...]"""
    by_tick = {}
    for t, us in tempos:
        by_tick[t] = us
    if 0 not in by_tick:
        by_tick[0] = 500000
    ticks = sorted(by_tick)
    secs = {}
    prev, cur, us = 0, 0.0, by_tick[0]
    for t in ticks:
        cur += (t - prev) * us / division / 1e6
        secs[t] = cur
        prev, us = t, by_tick[t]

    def at(tick):
        i = bisect.bisect_right(ticks, tick) - 1
        if i < 0:
            return tick * 500000 / division / 1e6
        return secs[ticks[i]] + (tick - ticks[i]) * by_tick[ticks[i]] / division / 1e6

    return at


def read_midi(path):
    """返回 [(开始秒, 时长秒, 音高), ...]"""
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
    notes = []
    for buf in tracks:
        events = _track_events(buf)
        track_end = max((e[0] for e in events), default=0)
        pending = {}
        for tick, kind, a, b, _c in events:
            if kind == "meta":
                if a == 0x51 and len(b) == 3:
                    tempos.append((tick, (b[0] << 16) | (b[1] << 8) | b[2]))
                continue
            hi, ch, d = a, b, _c
            if hi not in (0x80, 0x90) or len(d) < 2:
                continue
            if ch == 9:                    # 打击乐通道不出声
                continue
            note, vel = d[0], d[1]
            key = (ch, note)
            if hi == 0x90 and vel > 0:
                pending.setdefault(key, []).append(tick)
            else:
                q = pending.get(key)
                if q:
                    st = q.pop(0)
                    if tick > st:
                        notes.append((st, tick, note))
        # 轨道结束时还没抬起的音（有些 MIDI 结尾不写 note-off）
        for (ch, note), q in pending.items():
            for st in q:
                if track_end > st:
                    notes.append((st, track_end, note))

    to_sec = _tempo_fn(division, tempos)
    out = []
    for st, en, note in notes:
        s = to_sec(st)
        e = max(to_sec(en), s + 0.05)
        out.append((s, e - s, note))
    out.sort()
    return out


# ============================================================
# 三、简谱文本读取
# ============================================================

_NAME_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d+)$")
_DEG_RE = re.compile(r"^([#b]?)([1-7])((?:[',])*)$")
_ACC = {"#": 1, "b": -1, "": 0}


def token_to_midi(tok, base):
    m = _NAME_RE.match(tok)
    if m:
        pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()]
        return 12 * (int(m.group(3)) + 1) + pc + _ACC[m.group(2)]
    m = _DEG_RE.match(tok)
    if m:
        octv = m.group(3).count("'") - m.group(3).count(",")
        return base + 12 * octv + NATURAL_SEMI[int(m.group(2))] + _ACC[m.group(1)]
    raise ValueError(f"无法识别音符「{tok}」（支持 C4 / F#5 / Bb3 / 1 / #4' / 5, 等）")


def read_score(path, base):
    """简谱文本 -> ([(开始秒, 时长秒, 音高)], base)

    格式：
        tempo 110            # 每分钟拍数
        base 48              # 低音 1 的 MIDI 音高，48 = C3
        1:1 1:1 5:1 5:1      # 音名:拍数，1' 高八度，1, 低八度，#4 升，b3 降
        C4:0.5 D4:0.5        # 也可以直接写音名
        -:1                  # 休止

    注释：整行注释写成「# 空格…」或「; 注释」，行内注释用 ; 到行尾
          （这样 #4、b3 这种升降号不会被当成注释吃掉）
    """
    with open(path, encoding="utf-8-sig") as src:
        raw = src.read().splitlines()
    lines = []
    for ln in raw:
        ln = ln.split(";", 1)[0].strip()
        if not ln:
            continue
        # 只有「# + 空白」才算整行注释，#4:1 这种是升号音符
        if ln.startswith("#") and (len(ln) == 1 or ln[1].isspace()):
            continue
        lines.append(ln)

    bpm = 120.0
    for ln in lines:
        toks = ln.split()
        if not toks:
            continue
        if toks[0].lower() in ("tempo", "bpm") and len(toks) > 1:
            bpm = float(toks[1])
        elif toks[0].lower() == "base" and len(toks) > 1:
            base = int(toks[1])

    beat = 0.0
    notes = []
    for ln in lines:
        if not ln:
            continue
        toks = ln.split()
        if toks[0].lower() in ("tempo", "bpm", "base"):
            continue
        for tok in toks:
            if tok in ("|", "||"):
                continue
            name, dur = tok, 1.0
            if ":" in tok:
                name, val = tok.split(":", 1)
                dur = float(val)
            if name.lower() in ("-", "r", "rest"):
                beat += dur
                continue
            notes.append((beat, dur, token_to_midi(name, base)))
            beat += dur

    sec_per_beat = 60.0 / bpm
    return [(b * sec_per_beat, d * sec_per_beat, m) for b, d, m in notes], base


# ============================================================
# 四、把音符变成按键动作
# ============================================================

def build_actions(timeline, base, hold, sustain):
    """[(开始, 时长, 音高)] -> [(时间, 顺序, 按下/抬起, 键, 修饰键)]"""
    acts = []
    for t, dur, midi in timeline:
        f = fit_range(midi, base)
        letter, mod = key_for(f, base)
        down = max(0.0, t)
        length = min(max(dur, 0.05), 4.0) if sustain else hold
        up = down + max(length, 0.05)
        acts.append([down, 1, "down", letter, mod])
        acts.append([up, 0, "up", letter, mod])

    acts.sort(key=lambda a: (a[0], a[1]))

    # 同一个键上一次还没抬起就又要按下：把上一次的抬起提前，否则游戏收不到新的一次按下
    held = {}
    for a in acts:
        t, _order, kind, letter, mod = a
        key = (letter, mod)
        if kind == "down":
            prev = held.get(key)
            if prev is not None and prev[0] > t - 0.001:
                prev[0] = max(0.0, t - 0.001)
        else:
            held[key] = a
    acts.sort(key=lambda a: (a[0], a[1]))
    return [tuple(a) for a in acts]


# ============================================================
# 五、模拟键盘（SendInput）
# ============================================================

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = (("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t))


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = (("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t))


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = (("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD))


class _INPUTUNION(ctypes.Union):
    _fields_ = (("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT))


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = (("type", wt.DWORD), ("u", _INPUTUNION))


class Sender:
    """两种发送方式：

    - mode="sendinput"：SendInput + 扫描码（默认）
    - mode="post"     ：向指定窗口 PostMessage WM_KEYDOWN/WM_KEYUP
    """

    def __init__(self, scancode=True, mode="sendinput", hwnd=0):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        self.user32.SendInput.restype = wt.UINT
        self.user32.MapVirtualKeyW.argtypes = (wt.UINT, wt.UINT)
        self.user32.MapVirtualKeyW.restype = wt.UINT
        self.user32.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.user32.PostMessageW.restype = wt.BOOL
        self.scancode = scancode
        self.mode = mode
        self.hwnd = hwnd or 0
        self.codes = {}
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            vk = ord(ch)
            self.codes[ch] = (vk, self.user32.MapVirtualKeyW(vk, 0) & 0xFF)
        self.codes["shift"] = (0xA0, self.user32.MapVirtualKeyW(0xA0, 0) & 0xFF)
        self.codes["ctrl"] = (0xA2, self.user32.MapVirtualKeyW(0xA2, 0) & 0xFF)
        self.held = set()
        self.mods = {"shift": False, "ctrl": False}

    def _emit(self, name, up):
        vk, scan = self.codes[name]
        if self.mode == "post":
            hwnd = self.hwnd or foreground_hwnd()
            if not hwnd:
                raise RuntimeError("PostMessage 模式找不到目标窗口")
            if up:
                msg, lparam = WM_KEYUP, (1 | (scan << 16) | (1 << 30) | (1 << 31))
            else:
                msg, lparam = WM_KEYDOWN, (1 | (scan << 16))
            if not self.user32.PostMessageW(hwnd, msg, vk, lparam):
                raise ctypes.WinError(ctypes.get_last_error())
            return
        flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_SCANCODE if self.scancode else 0)
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = _KEYBDINPUT(vk, scan if self.scancode else 0, flags, 0, 0)
        n = self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if n != 1:
            raise ctypes.WinError(ctypes.get_last_error())


    def key_down(self, ch):
        self._emit(ch, False)
        self.held.add(ch)

    def key_up(self, ch):
        self._emit(ch, True)
        self.held.discard(ch)

    def mod_on(self, mod):
        if mod and not self.mods[mod]:
            self._emit(mod, False)
            self.mods[mod] = True

    def mod_off(self, mod):
        if mod and self.mods[mod]:
            self._emit(mod, True)
            self.mods[mod] = False

    def release_all(self):
        for ch in list(self.held):
            try:
                self.key_up(ch)
            except Exception:
                pass
        for mod in ("shift", "ctrl"):
            try:
                self.mod_off(mod)
            except Exception:
                pass


@lru_cache(maxsize=1)
def _u32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = wt.HWND
    u.GetWindowTextLengthW.argtypes = (wt.HWND,)
    u.GetWindowTextW.argtypes = (wt.HWND, wt.LPWSTR, ctypes.c_int)
    u.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
    return u


def _win_title(hwnd, u=None):
    if not hwnd:
        return ""
    u = u or _u32()
    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def foreground_hwnd():
    return _u32().GetForegroundWindow() or 0


def foreground_title():
    return _win_title(foreground_hwnd())


def window_pid(hwnd):
    pid = wt.DWORD(0)
    _u32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def process_exe(pid):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        k32.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return "?"
    finally:
        k32.CloseHandle(h)


def is_elevated(pid):
    """目标进程是否以管理员身份运行（None = 查不到，可能被反作弊保护）"""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)

    class TOKEN_ELEVATION(ctypes.Structure):
        _fields_ = (("TokenIsElevated", wt.DWORD),)

    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        tok = wt.HANDLE()
        if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
            return None
        try:
            te = TOKEN_ELEVATION()
            size = wt.DWORD(ctypes.sizeof(te))
            if adv.GetTokenInformation(tok, 20, ctypes.byref(te), size, ctypes.byref(size)):
                return bool(te.TokenIsElevated)
            return None
        finally:
            k32.CloseHandle(tok)
    finally:
        k32.CloseHandle(h)


def _visible_windows():
    """保留系统枚举顺序，异常不能跨越 ctypes 回调边界。"""
    if sys.platform != "win32":
        return []
    try:
        u = _u32()
        callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        u.EnumWindows.argtypes = (callback, wt.LPARAM)
        u.EnumWindows.restype = wt.BOOL
        u.IsWindowVisible.argtypes = (wt.HWND,)
        u.IsWindowVisible.restype = wt.BOOL
        windows = []

        @callback
        def collect(hwnd, _lparam):
            try:
                if u.IsWindowVisible(hwnd):
                    title = _win_title(hwnd, u).strip()
                    if title:
                        windows.append((hwnd, title))
                return True
            except Exception:
                return False

        return windows if u.EnumWindows(collect, 0) else []
    except Exception:
        return []


def list_visible_windows() -> list[str]:
    """列出有标题的可见顶层窗口，同名窗口只显示一次。"""
    return list(dict.fromkeys(title for _, title in _visible_windows()))


def find_window(substr):
    """按标题子串找可见窗口，返回 hwnd（找不到返回 0）。"""
    keyword = substr.lower()
    return next((hwnd for hwnd, title in _visible_windows() if keyword in title.lower()), 0)


def probe(seconds):
    """诊断：实时打印前台窗口的标题 / 进程 / 是否管理员，用来确认游戏窗口信息"""
    me = os.getpid()
    print(f"本程序 PID {me}，管理员权限 = {is_elevated(me)}")
    print(f"接下来 {seconds:.0f} 秒内请切到游戏窗口（打开钢琴界面），下面实时显示前台窗口：\n")
    end = time.time() + seconds
    last = None
    try:
        while time.time() < end:
            hwnd = foreground_hwnd()
            title = _win_title(hwnd)
            pid = window_pid(hwnd)
            exe = os.path.basename(process_exe(pid)) if pid else "?"
            elev = is_elevated(pid)
            line = f"标题={title!r}  进程={exe}  pid={pid}  管理员={elev}"
            if line != last:
                print(f"{time.strftime('%H:%M:%S')}  {line}")
                last = line
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    print("\n诊断结束。可用 --window 或界面中的窗口标题限定前台窗口。")
    print("权限级别不同可能导致输入失败。建议在普通权限下运行。")


def start_panic(stop):
    """F12 急停"""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    VK_F12 = 0x7B

    def loop():
        while not stop.is_set():
            if user32.GetAsyncKeyState(VK_F12) & 0x8000:
                stop.set()
                print("\n[F12] 已停止")
                return
            time.sleep(0.02)

    threading.Thread(target=loop, daemon=True).start()


def _sleep_until(target):
    while True:
        remain = target - time.perf_counter()
        if remain <= 0:
            return
        if remain > 0.002:
            time.sleep(remain - 0.001)


# ============================================================
# 六、播放
# ============================================================

def _notify_progress(callback, elapsed, total):
    # 进度只用于显示，窗口关闭或回调异常都不能影响输入和松键。
    try:
        callback(max(0.0, min(elapsed, total)), total)
    except Exception:
        pass


def scheduled_events(events, speed, stop_evt, guard=None, humanize=0.0, on_progress=None):
    """按绝对时间依次交付键盘或圆盘事件。每一轮以最后一个动作的时间为总时长。"""
    if on_progress is not None:
        total = events[-1][0] / speed if events else 0.0
        _notify_progress(on_progress, 0.0, total)
    t0 = time.perf_counter()
    next_tick = t0 + 0.1
    for event in events:
        if stop_evt.is_set():
            return
        jitter = random.uniform(-humanize, humanize) if humanize else 0.0
        target = t0 + event[0] / speed + jitter
        # CLI 和 GUI 在长休止中都响应停止，按绝对时间计时以免累积误差。
        while next_tick < target:
            _sleep_until(next_tick)
            if stop_evt.is_set():
                return
            now = time.perf_counter()
            if on_progress is not None:
                _notify_progress(on_progress, now - t0, total)
                if stop_evt.is_set():
                    return
            next_tick = max(next_tick, now) + 0.1
        _sleep_until(target)
        if stop_evt.is_set():
            return
        if guard is not None:
            guard()
            if stop_evt.is_set():
                return
        yield event
    if on_progress is not None and not stop_evt.is_set():
        _notify_progress(on_progress, total, total)


def play(actions, speed, humanize, stop_evt, sender, guard=None, loop=False, on_progress=None):
    while True:
        t0 = time.perf_counter()
        for _t, _order, kind, letter, mod in scheduled_events(
                actions, speed, stop_evt, guard, humanize, on_progress):
            if kind == "down":
                if mod is None:
                    # 上一个升降号音还把 Shift/Ctrl 扣着的话先松开，
                    # 否则这个自然音会被游戏当成半音（Shift+T 就变成 #5）
                    for m in ("shift", "ctrl"):
                        sender.mod_off(m)
                sender.mod_on(mod)
                if stop_evt.is_set():
                    return
                sender.key_down(letter)
            else:
                sender.key_up(letter)
                sender.mod_off(mod)
        if not loop or not actions or stop_evt.is_set():
            return
        print(f"循环：上次用时 {time.perf_counter() - t0:.1f}s，重来…（F12 停止）")


# ============================================================
# 七、命令行
# ============================================================

def print_mapping(base):
    print(f"低音 1 = MIDI {base}（{midi_name(base)}），可用音域 {midi_name(base)} ~ {midi_name(base + 35)}")
    print("（Shift = 升半音，Ctrl = 降半音；同一个键 + 修饰键 = 相邻半音）")
    print(f"低音 1~7 = {midi_name(base)}~{midi_name(base + 11)}，"
          f"中音 = {midi_name(base + 12)}~{midi_name(base + 23)}，"
          f"高音 = {midi_name(base + 24)}~{midi_name(base + 35)}\n")
    for row in (0, 1, 2):
        cells = []
        for semi in range(12):
            mod, deg = SEMI_TABLE[semi]
            cells.append(f"{SEMI_LABEL[semi]}={MOD_PREFIX[mod]}{LETTERS[row][deg - 1]}")
        print(f"{ROW_NAMES[row]}  " + "  ".join(cells))


def show(timeline, base, limit=40):
    total = max(t + d for t, d, m in timeline)
    print(f"\n时间轴（前 {min(limit, len(timeline))} 个，共 {len(timeline)} 个，总长 {total:.2f}s）")
    for t, d, m in timeline[:limit]:
        f = fit_range(m, base)
        letter, mod = key_for(f, base)
        tag = "" if f == m else "  (八度折叠)"
        print(f"  {t:8.3f}s  {midi_name(f):<4} 时长{d:5.2f}s → {MOD_PREFIX[mod]}{letter}{tag}")
    if len(timeline) > limit:
        print(f"  …… 后面还有 {len(timeline) - limit} 个音符")


def run_self_test(args):
    notes = []
    t = 0.0
    for row in (0, 1, 2):
        for deg in range(1, 8):
            notes.append((t, 0.3, args.base + row * 12 + NATURAL_SEMI[deg]))
            t += 0.45
    for row in (2, 1, 0):
        for deg in range(7, 0, -1):
            notes.append((t, 0.3, args.base + row * 12 + NATURAL_SEMI[deg]))
            t += 0.45
    actions = build_actions(notes, args.base, 0.10, False)
    print("试音阶：低音→高音再回来，每个音 0.45s。请把游戏窗口切到前台。")
    return play_keyboard_cli(args, actions)


def _make_sender(args, hwnd=None, sender_class=None):
    sender_class = sender_class or Sender
    if getattr(args, "post", False):
        if hwnd is None:
            hwnd = find_window(args.window) if args.window else foreground_hwnd()
        if not hwnd:
            raise RuntimeError("兼容模式找不到目标窗口：先用 --probe 看标题，再用 --window 指定")
        print(f"兼容模式（PostMessage）：窗口 0x{hwnd:X}「{_win_title(hwnd)}」")
        return sender_class(scancode=not args.no_scancode, mode="post", hwnd=hwnd)
    return sender_class(scancode=not args.no_scancode)


def _focus_guard(args):
    if not args.window or args.ignore_focus:
        return None

    def guard():
        title = foreground_title()
        if args.window.lower() not in title.lower():
            raise RuntimeError(f"前台窗口变成了「{title}」，已停止演奏。")

    return guard


def play_keyboard_cli(args, actions, *, speed=1.0, humanize=0.0, loop=False, sender_class=None):
    """钢琴、吉他键位和单键测试共用倒计时、急停监听和松键流程。"""
    stop = threading.Event()
    start_panic(stop)
    sender = None
    try:
        if not cli_common.countdown(args.countdown, stop):
            return 0
        guard = _focus_guard(args)
        if guard:
            guard()
        sender = _make_sender(args, sender_class=sender_class)
        play(actions, speed, humanize, stop, sender, guard=guard, loop=loop)
    except KeyboardInterrupt:
        print("\n已中断")
    except RuntimeError as e:
        print(e)
        return 1
    finally:
        stop.set()
        if sender:
            sender.release_all()
    print("结束。")
    return 0


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="游戏内自动弹奏：MIDI / 简谱 -> 模拟键盘",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("song", nargs="?", help="谱子文件：.mid 或简谱 .txt")
    p.add_argument("--base", type=int, default=48, help="低音 1 的 MIDI 音高，默认 48 = C3")
    p.add_argument("--auto-base", action="store_true",
                   help="MIDI 自动选音域（在几个八度里挑折叠最少的位置）")
    p.add_argument("--max-notes", type=int, default=0, metavar="N",
                   help="同一时刻最多保留 N 个音（只留最高的，0=不限；伴奏太厚时用）")
    p.add_argument("--melody", action="store_true", help="只弹旋律（= --max-notes 1）")
    p.add_argument("--speed", type=float, default=1.0, help="整体速度倍率，默认 1.0")
    p.add_argument("--hold", type=float, default=0.08, help="每个键按住多久（秒），默认 0.08")
    p.add_argument("--sustain", action="store_true", help="按音符实际时长按住（适合长音）")
    p.add_argument("--humanize", type=float, default=0.0, help="节奏随机抖动（秒），如 0.01")
    p.add_argument("--transpose", type=int, default=0, help="整体移调半音数")
    p.add_argument("--countdown", type=float, default=3.0, help="开始前倒计时秒数")
    p.add_argument("--window", default=None, help="窗口标题包含这个子串时才弹/只弹它")
    p.add_argument("--ignore-focus", action="store_true", help="不检查前台窗口")
    p.add_argument("--dry-run", action="store_true", help="只打印时间轴，不按键")
    p.add_argument("--mapping", action="store_true", help="打印键位表")
    p.add_argument("--self-test", action="store_true", help="实际发送按键试音阶，不能与 --dry-run 同用")
    p.add_argument("--loop", action="store_true", help="循环播放，F12 停止")
    p.add_argument("--limit", type=float, default=0.0, help="只弹开头 N 秒（试听）")
    p.add_argument("--no-scancode", action="store_true", help="用虚拟键码而不是扫描码")
    p.add_argument("--post", action="store_true",
                   help="兼容模式：用 PostMessage 发送窗口消息")
    p.add_argument("--probe", nargs="?", type=float, const=12.0, default=None,
                   help="诊断：打印 N 秒内前台窗口的标题/进程/管理员状态（默认 12 秒）")
    return cli_common.parse_playback_args(p, argv)


def main(argv=None):
    cli_common.configure_utf8()
    args = parse_args(argv)
    if args.mapping:
        print_mapping(args.base)
        return 0

    if sys.platform != "win32":
        print("这个程序只能在 Windows 上模拟按键。")
        return 1

    if args.probe is not None:
        probe(args.probe)
        return 0

    if args.self_test:
        args.countdown = 0
        return run_self_test(args)

    if not args.song:
        print("用法：python piano_auto.py <song.mid | song.txt> [选项]")
        print("试键位：python piano_auto.py --mapping")
        print("试声音：python piano_auto.py --self-test")
        return 2

    try:
        if args.song.lower().endswith((".mid", ".midi")):
            timeline, base = read_midi(args.song), args.base
        else:
            timeline, base = read_score(args.song, args.base)
    except Exception as e:
        print("读取谱子失败：", e)
        return 1

    if not timeline:
        print("谱子里没有音符。")
        return 1

    if args.transpose:
        timeline = [(t, d, m + args.transpose) for t, d, m in timeline]
    if args.limit:
        timeline = [x for x in timeline if x[0] <= args.limit]
        if not timeline:
            print("这个时间段里没有音符。")
            return 1

    if args.auto_base and args.song.lower().endswith((".mid", ".midi")):
        nb = best_base(timeline, base)
        if nb != base:
            print(f"自动选音域：低音 1 = {midi_name(nb)}（{nb}），原来 {midi_name(base)}（{base}）")
            base = nb

    max_notes = 1 if args.melody else args.max_notes
    if max_notes:
        before = len(timeline)
        timeline = thin_chords(timeline, max_notes)
        if len(timeline) != before:
            print(f"减薄和声：同一时刻最多留 {max_notes} 个音，{before} → {len(timeline)} 个音符")

    folded = sum(1 for _t, _d, m in timeline if fit_range(m, base) != m)
    total = max(t + d for t, d, m in timeline)
    print(f"谱子：{args.song}")
    print(f"音符：{len(timeline)} 个，时长 {total:.1f}s，音域 {midi_name(base)} ~ {midi_name(base + 35)}")
    if folded:
        print(f"其中 {folded} 个音符超出这个键盘的音域，已按八度折叠（音名不变）")

    actions = build_actions(timeline, base, args.hold, args.sustain)

    if args.dry_run:
        show(timeline, base)
        print(f"\n按键动作 {len(actions)} 个。预览模式未发送按键。")
        return 0

    print(f"\n{args.countdown:.0f} 秒后开始，请马上把游戏窗口切到前台（F12 停止）")
    return play_keyboard_cli(args, actions, speed=args.speed, humanize=args.humanize, loop=args.loop)


if __name__ == "__main__":
    sys.exit(main())
