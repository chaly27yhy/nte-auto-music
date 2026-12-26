# -*- coding: utf-8 -*-
"""跨页实机检查。只记录动作时间，不采集屏幕内容。--dry-run 只预览。"""

import argparse
import os
import sys
import threading
import time

import guitar_auto as ga
import gui_common as ui

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "_check")


class LiveSender(ga.GuitarSender):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.log = []

    def _stamp(self, text):
        self.log.append((time.perf_counter() - self.t0, text))

    def _tap(self, key, hold=ga.FLIP_HOLD, gap=ga.FLIP_GAP):
        self._stamp(f"tap {key}")
        super()._tap(key, hold, gap)

    def _switch_to(self, page, stop_evt, guard=None):
        before = self.page
        super()._switch_to(page, stop_evt, guard)
        self._stamp(f"switch {before}->{self.page}")

    def _click(self, direction):
        self._stamp("click " + direction)
        super()._click(direction)


def main(argv=None):
    ga.cli_common.configure_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("song", nargs="?", default=os.path.join(HERE, "songs", "crosspage.txt"))
    parser.add_argument("--window", default="异环")
    parser.add_argument("--switch-lead", type=float, default=0.45)
    parser.add_argument("--dry-run", action="store_true")
    args = ga.cli_common.parse_playback_args(parser, argv)
    sheet = ga.read_sheet(args.song)
    page = sheet.page or "1"
    events = ga.build_events(sheet, switch_lead=args.switch_lead, start_page=page)
    if args.dry_run:
        ga.show_events(events)
        return
    data = ga.load_chords()
    coords = ga.coords_for(data, page, sheet.mode)
    if any(name not in coords for _, kind, name in events if kind == "move"):
        raise SystemExit("请先在吉他界面校准圆盘并保存。")
    stop = threading.Event()
    ga.pa.start_panic(stop)
    try:
        print("倒计时 2 秒，请切回游戏。F12 可停止。", flush=True)
        if not ga.cli_common.countdown(2, stop):
            return
        hwnd = ui.check_playback_window(args.window)
        ui.check_privilege(hwnd, ui.current_elevation(), print)
        sender = LiveSender(coords, page=page, mode=sheet.mode)
        sender.bind_window(data, page, hwnd)
        sender.t0 = time.perf_counter()
        sender.play_events(events, 1.0, stop, guard=ui.foreground_guard(args.window, hwnd))
    finally:
        stop.set()

    lines = ["谱子 " + os.path.basename(args.song), f"模式 {sheet.mode}  起始页 {page}",
             f"事件 {len(events)} 个", ""]
    lines += [f"{t:7.3f}s  {txt}" for t, txt in sender.log]
    if str(sender.page) != str(sheet.blocks[-1][2]):
        lines.append(f"结束页 {sender.page} != 最后一页 {sheet.blocks[-1][2]}")
    os.makedirs(OUT, exist_ok=True)
    report = os.path.join(OUT, "report.txt")
    ga.pa.write_text_atomic(report, "\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)
    print("动作时间报告已保存到", report, flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc))
