# -*- coding: utf-8 -*-
"""实机检查：播放一首跨页谱子，同时每 0.8 秒截一张图，最后写成报告。

用法（会模拟真实输入并截取桌面，请先关闭含敏感信息的窗口）：
    python _live_check.py            # 默认 songs/crosspage.txt
    python _live_check.py 别的谱子.txt

产物：
    _check/shot_00.bmp ... （截图）
    _check/report.txt（时间轴 + 每个动作的实际执行时间）
"""
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "piano"))
sys.path.insert(0, HERE)

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

import guitar_auto as ga  # noqa: E402

OUT = os.path.join(HERE, "_check")
os.makedirs(OUT, exist_ok=True)

W, H = 2560, 1600

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

user32.GetDC.restype = ctypes.c_void_p
user32.GetDC.argtypes = [ctypes.c_void_p]
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                         ctypes.c_uint]
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


def grab(path):
    hdc = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, W, H)
    gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, W, H, hdc, 0, 0, 0x00CC0020)  # SRCCOPY
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = W
    bi.bmiHeader.biHeight = -H
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(W * H * 4)
    gdi32.GetDIBits(mem, bmp, 0, H, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, hdc)
    neg_h = (-H) & 0xFFFFFFFF
    header = b"BM" + (54 + len(buf)).to_bytes(4, "little") + b"\0\0\0\0" + (54).to_bytes(4, "little")
    info = (40).to_bytes(4, "little") + W.to_bytes(4, "little") + neg_h.to_bytes(4, "little")
    info += (1).to_bytes(2, "little") + (32).to_bytes(2, "little") + (0).to_bytes(4, "little")
    info += (len(buf)).to_bytes(4, "little") + b"\0" * 16
    with open(path, "wb") as f:
        f.write(header + info + buf.raw)


class LiveSender(ga.GuitarSender):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.log = []
        self.t0 = None

    def _stamp(self, text):
        self.log.append((time.perf_counter() - self.t0, text))

    def _tap(self, key, hold=0.05, gap=0.14):
        self._stamp(f"tap {key}")
        super()._tap(key, hold, gap)

    def _switch_to(self, page, stop_evt):
        before = self.page
        super()._switch_to(page, stop_evt)
        self._stamp(f"switch {before}->{self.page}")

    def _click(self, direction):
        self._stamp("click " + direction)
        super()._click(direction)

    def play(self, events, speed=1.0, countdown=2.0):
        print("倒计时 %.1f 秒，请保持游戏在前台……" % countdown, flush=True)
        time.sleep(countdown)
        self.t0 = time.perf_counter()
        stop = threading.Event()
        dur = events[-1][0] / speed + 1.5
        shots = []
        thread = threading.Thread(target=self._shots, args=(dur + countdown,), daemon=True)
        thread.start()
        try:
            self.play_events(events, speed, stop)
        finally:
            thread.join(timeout=dur + countdown)
        return shots

    def _shots(self, total):
        k = 0
        start = time.perf_counter()
        while time.perf_counter() - start < total:
            grab(os.path.join(OUT, f"shot_{k:02d}.bmp"))
            k += 1
            time.sleep(0.8)


def focus_game():
    hwnd = ga.pa.find_window("异环")
    if not hwnd:
        raise SystemExit("没找到「异环」窗口，先把游戏打开")
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    time.sleep(0.4)
    print("前台窗口:", ga.pa.foreground_title(), flush=True)


def main():
    ga.cli_common.configure_utf8()
    song = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "songs", "crosspage.txt")
    sheet = ga.read_sheet(song)
    events = ga.build_events(sheet, hover=0.05, switch_lead=args_switch_lead())
    coords = ga.coords_for(ga.load_chords(), sheet.page, sheet.mode)
    if not coords:
        raise SystemExit("尚未校准圆盘，请先在吉他界面点击「校准本页」。")
    focus_game()
    sender = LiveSender(coords, click_hold=0.02, page=sheet.page)
    sender.play(events, speed=1.0, countdown=2.0)

    lines = ["谱子: " + os.path.basename(song), f"模式: {sheet.mode}  起始页: {sheet.page}",
             f"事件: {len(events)} 个", ""]
    lines += [f"{t:7.3f}s  {txt}" for t, txt in sender.log]
    if str(sender.page) != str(sheet.blocks[-1][2]):
        lines.append(f"结束页 {sender.page} != 最后一页 {sheet.blocks[-1][2]}")
    with open(os.path.join(OUT, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)
    print("截图在", OUT, flush=True)


def args_switch_lead():
    lead = 0.45
    for i, a in enumerate(sys.argv):
        if a == "--switch-lead" and i + 1 < len(sys.argv):
            lead = float(sys.argv[i + 1])
    return lead


if __name__ == "__main__":
    main()
