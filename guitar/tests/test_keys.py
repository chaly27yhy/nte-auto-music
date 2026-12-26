# -*- coding: utf-8 -*-
"""guitar_keys.py 的离线自测：键位映射 + 动作序列 + 用假发送器跑一遍 play()。"""

import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import guitar_keys as gk
import piano_auto as pa


class FakeSender:
    def __init__(self):
        self.codes = {}
        self.mods = {}
        self.events = []

    def mod_on(self, mod):
        self.mods[mod] = True
        self.events.append(("mod_on", mod))

    def mod_off(self, mod):
        self.mods[mod] = False
        self.events.append(("mod_off", mod))

    def key_down(self, letter):
        self.events.append(("down", letter))

    def key_up(self, letter):
        self.events.append(("up", letter))

    def release_all(self):
        pass


def t_mapping():
    assert gk.key_for(40) == "A", gk.key_for(40)
    assert gk.key_for(48) == "L", gk.key_for(48)
    assert gk.key_for(50) == "'", gk.key_for(50)
    assert gk.key_for(51) == "\r", repr(gk.key_for(51))
    assert gk.key_for(52) == "Q", gk.key_for(52)
    assert gk.key_for(60) == "O", gk.key_for(60)
    assert gk.key_for(61) == "P", gk.key_for(61)
    assert gk.key_for(75) == "=", gk.key_for(75)
    assert gk.key_label("\r") == "Enter"
    assert gk.fit_range(36) == 48, gk.fit_range(36)
    assert gk.fit_range(84) == 72, gk.fit_range(84)
    assert gk.note_label(40) == "E3", gk.note_label(40)
    assert gk.note_label(48) == "C4", gk.note_label(48)
    assert gk.note_label(75) == "D#6", gk.note_label(75)
    assert gk.note_label(36) == "C3", gk.note_label(36)


def t_actions():
    acts = gk.build_actions([(0.0, 0.5, 48), (0.1, 0.5, 48)], hold=0.5)
    downs = [a[0] for a in acts if a[2] == "down"]
    ups = [a[0] for a in acts if a[2] == "up"]
    assert downs == [0.0, 0.1], downs
    assert ups[0] < downs[1], (downs, ups)
    # 不同音同时按下，两个键都在
    acts = gk.build_actions([(1.0, 0.4, 60), (1.0, 0.4, 64)], hold=0.1)
    assert [a[3] for a in acts if a[2] == "down"] == ["O", "1"], acts


def t_play():
    actions = gk.build_actions([(0.0, 0.3, 60), (0.1, 0.3, 61)])
    sender = FakeSender()
    pa.play(actions, 1000.0, 0.0, threading.Event(), sender)
    downs = [e[1] for e in sender.events if e[0] == "down"]
    ups = [e[1] for e in sender.events if e[0] == "up"]
    assert downs == ["O", "P"], sender.events
    assert len(ups) == 2, sender.events


def main():
    for name, fn in (("mapping", t_mapping), ("actions", t_actions), ("play", t_play)):
        fn()
        print(f"[PASS] {name}")
    print("guitar_keys 自测通过（键位 / 动作序列 / play 流程）")


if __name__ == "__main__":
    main()
