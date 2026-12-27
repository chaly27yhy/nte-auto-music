# -*- coding: utf-8 -*-
"""生成一批测试用 MIDI，覆盖解析器要处理的各种情况。

运行：python tests/gen_midis.py --output-dir <空目录>
"""

import argparse
from pathlib import Path
import struct


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def track(events):
    """events: [(delta_ticks, raw_event_bytes), ...]"""
    data = b"".join(vlq(d) + e for d, e in events)
    return b"MTrk" + struct.pack(">I", len(data)) + data


def midi(tracks, division=96, fmt=1):
    header = b"MThd" + struct.pack(">IHHH", 6, fmt, len(tracks), division)
    return header + b"".join(tracks)


SAMPLES = {}
TEMPO = lambda us: b"\xff\x51\x03" + struct.pack(">I", us)[1:]  # noqa: E731

# ------------------------------------------------------------------
# basic.mid：format 1，两轨；和弦、running status、超音域折叠
#   轨 0：C4 D4 E4，C4+E4+G4 和弦，C5，C7（超出 3 个八度，测折叠）
#   轨 1：A4 + G4（后半段用 running status 省略状态字节）
#   96 ticks/拍，tempo 120 BPM（0.5s/拍，1 tick = 1/96*0.5s）
# ------------------------------------------------------------------
t0 = [
    (0, TEMPO(500000)),
    (0, b"\x90\x3c\x64"),   # C4 on  tick 0
    (96, b"\x80\x3c\x40"),  # C4 off tick 96
    (0, b"\x90\x3e\x64"),   # D4 on
    (96, b"\x80\x3e\x40"),  # D4 off tick 192
    (0, b"\x90\x40\x64"),   # E4 on
    (192, b"\x80\x40\x40"),  # E4 off tick 384
    (0, b"\x90\x3c\x64"),   # 和弦 C4
    (0, b"\x90\x40\x64"),   # 和弦 E4
    (0, b"\x90\x43\x64"),   # 和弦 G4
    (96, b"\x80\x3c\x40"),
    (0, b"\x80\x40\x40"),
    (0, b"\x80\x43\x40"),   # 和弦 off tick 480
    (0, b"\x90\x48\x64"),   # C5 on tick 480
    (96, b"\x80\x48\x40"),  # C5 off tick 576
    (0, b"\x90\x60\x64"),   # C7 on tick 576（超出音域 → 折叠）
    (96, b"\x80\x60\x40"),  # C7 off tick 672
]

t1 = [
    (0, b"\x91\x45\x50"),   # A4 on  tick 0
    (240, b"\x43\x50"),     # G4 on  tick 240（running status：沿用上一条 0x91 的状态）
    (96, b"\x81\x45\x40"),  # A4 off tick 336
    (0, b"\x81\x43\x40"),   # G4 off tick 336
]

SAMPLES["basic.mid"] = midi([track(t0), track(t1)], division=96, fmt=1)

# ------------------------------------------------------------------
# tempo_running.mid：format 0，单轨、running status、note-on vel=0 当 note-off、
# 中途变速（tick 240 从 500000 变成 1000000 微秒/拍 = 从 120 BPM 变 60 BPM）
# 480 ticks/拍
#   C4：tick 0..240         -> 0.25s
#   D4：tick 240..720       -> 0.25s + 0.5s = 0.75s
#   A4：tick 720..960       -> 0.5s
# ------------------------------------------------------------------
t = [
    (0, TEMPO(500000)),
    (0, b"\x90\x3c\x64"),     # C4 on  tick 0
    (0, b"\x90\x40\x64"),     # E4 on  tick 0（和弦）
    (240, b"\x80\x3c\x40"),   # C4 off tick 240
    (0, b"\x80\x40\x40"),     # E4 off tick 240
    (0, TEMPO(1000000)),      # 变速 tick 240
    (0, b"\x90\x3e\x64"),     # D4 on  tick 240
    (480, b"\x3e\x00"),       # D4 off tick 720（running status + vel=0 表示抬键）
    (0, b"\x90\x45\x50"),     # A4 on  tick 720
    (240, b"\x45\x00"),       # A4 off tick 960（running status + vel=0）
]

SAMPLES["tempo_running.mid"] = midi([track(t)], division=480, fmt=0)

# ------------------------------------------------------------------
# hanging.mid：结尾不给 note-off 的音，应该在轨道末尾被收尾
#   C4：tick 0 按，无抬起；D4：tick 96 按，无抬起（应为 0 长度被丢掉）
#   轨道最后事件 tick 96 -> C4 时长 (96-0)/96*0.5 = 0.5s
# ------------------------------------------------------------------
t = [
    (0, TEMPO(500000)),
    (0, b"\x90\x3c\x64"),   # C4 on tick 0，不抬起
    (96, b"\x90\x3e\x64"),  # D4 on tick 96，也不抬起
]

SAMPLES["hanging.mid"] = midi([track(t)], division=96, fmt=0)

# ------------------------------------------------------------------
# tempo_track.mid：format 1，tempo 全在单独的轨 0 里，音符在轨 1
#   tempo 500000 tick 0，250000（240 BPM）tick 192
#   C4：tick 0..96  -> 0.5s
#   D4：tick 96..384 -> 96 ticks @0.5s/拍 + 192 ticks @0.25s/拍 = 1.0s
# ------------------------------------------------------------------
t_meta = [
    (0, b"\xff\x03\x04pian"),   # 轨名（meta 0x03）
    (0, TEMPO(500000)),
    (192, TEMPO(250000)),
]
t_note = [
    (0, b"\x90\x3c\x64"),   # C4 on  tick 0
    (96, b"\x80\x3c\x40"),  # C4 off tick 96
    (0, b"\x90\x3e\x64"),   # D4 on  tick 96
    (288, b"\x80\x3e\x40"),  # D4 off tick 384
]

SAMPLES["tempo_track.mid"] = midi([track(t_meta), track(t_note)], division=96, fmt=1)

# ------------------------------------------------------------------
# mixed_events.mid：各种非音符事件混在一起，确认解析器不跑偏
#   sysex、poly aftertouch、controller、pitch bend、program change、
#   channel pressure、渠道 10 打击乐（应被忽略）、第 2 通道的音（应保留）
# ------------------------------------------------------------------
t = [
    (0, b"\xff\x03\x04pian"),
    (0, b"\xf0\x05\x7e\x7f\x09\x01\xf7"),   # sysex，跳过
    (0, b"\x90\x3c\x64"),                  # C4 on  tick 0
    (0, b"\xa0\x3c\x40"),                  # poly aftertouch
    (0, b"\xb0\x07\x64"),                  # controller
    (96, b"\x80\x3c\x40"),                 # C4 off tick 96
    (0, b"\xe0\x00\x40"),                  # pitch bend
    (0, b"\xc0\x05"),                      # program change（1 字节数据）
    (0, b"\xd0\x40"),                      # channel pressure（1 字节数据）
    (0, b"\x99\x24\x64"),                  # 渠道 10 打击乐 on
    (96, b"\x89\x24\x40"),                 # 打击乐 off
    (0, b"\x92\x40\x64"),                  # E4 on  tick 192（通道 2）
    (96, b"\x82\x40\x40"),                 # E4 off tick 288
]

SAMPLES["mixed_events.mid"] = midi([track(t)], division=96, fmt=0)


def generate(output_dir):
    """只创建新文件，误传仓库样本目录时也不覆盖原件。"""
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in SAMPLES.items():
        with (folder / name).open("xb") as dst:
            dst.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在指定目录创建测试 MIDI，不覆盖已有文件。")
    parser.add_argument("--output-dir", type=Path, required=True)
    generate(parser.parse_args().output_dir)
