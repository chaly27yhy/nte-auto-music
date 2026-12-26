# -*- coding: utf-8 -*-
"""生成测试用 MIDI：4 小节 C / G / Am / F 大三和弦（4/4，120BPM，480 ticks/拍）。

用法：python gen_chord_midi.py [输出路径]
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DIV = 480
TEMPO = b"\xff\x51\x03" + struct.pack(">I", 500000)[1:]  # 120 BPM


def vlq(n):
    out = bytearray([n & 0x7F])
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def track(events):
    """events: [(tick, bytes)] -> MTrk"""
    body = bytearray()
    last = 0
    for tick, data in sorted(events, key=lambda e: e[0]):
        body += vlq(tick - last) + data
        last = tick
    body += b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


CHORDS = [  # (名字, 三个音，根音在低音)
    ("C", (48, 52, 55)),
    ("G", (43, 47, 50)),
    ("Am", (45, 48, 52)),
    ("F", (41, 45, 48)),
]

events = [(0, TEMPO)]
bar = DIV * 4
for i, (_name, notes) in enumerate(CHORDS):
    start = i * bar
    for n in notes:
        events.append((start, bytes([0x90, n, 0x64])))
        events.append((start + bar - DIV // 8, bytes([0x80, n, 0x40])))

data = b"MThd" + struct.pack(">IHHH", 6, 0, 1, DIV) + track(events)
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "chord_prog.mid")
with open(out, "wb") as f:
    f.write(data)
print("wrote", out, len(data), "bytes")
