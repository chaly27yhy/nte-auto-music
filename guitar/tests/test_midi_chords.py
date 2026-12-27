# -*- coding: utf-8 -*-
"""圆盘模式读 MIDI 的测试：自动配和弦、跨页、错误提示。"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import guitar_auto as ga

# 注意：piano 目录下也有 gui.py，按路径显式加载本目录的 gui，避免同名冲突
import importlib.util
_spec = importlib.util.spec_from_file_location("guitar_gui", os.path.join(ROOT, "gui.py"))
gui_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gui_mod)

MIDI = os.path.join(HERE, "chord_prog.mid")
PY = sys.executable


def t_extract():
    """C / G / Am / F 四小节 -> 自动配和弦，并给出翻页。"""
    assert os.path.exists(MIDI), f"缺少测试素材 {MIDI}（先跑 tests/gen_chord_midi.py）"
    sheet, prog, text = ga.midi_to_sheet(MIDI)
    assert prog == ["C", "G", "Am", "F/A"], prog
    assert sheet.tempo == 120.0, sheet.tempo
    pages = [p for _n, _b, p in sheet.blocks]
    assert pages == ["1", "1", "1", "4"], pages
    assert sheet.page in (None, "1"), sheet.page      # 生成文本第一条 page 是 1
    assert "page 4" in text and "F/A:4" in text, text

    ev = ga.build_events(sheet, hover=0.0, switch_lead=0.2, start_page="1")
    kinds = [(round(t, 2), k, v) for t, k, v in ev if k == "switch"]
    assert kinds and kinds[0][1] == "switch" and kinds[0][2] == "4", kinds
    downs = [t for t, k, _v in ev if k == "down"]
    ups = [t for t, k, _v in ev if k == "up"]
    # D-DU-UDU：每小节 3 下 + 3 上，共 4 小节
    assert len(downs) == 12 and len(ups) == 12, (len(downs), len(ups))
    assert downs[0] >= 0, downs[:3]


def t_best_chord():
    # C 大三和弦：C E G
    w = {0: 1.0, 4: 1.0, 7: 1.0}
    assert ga._best_chord(w) == "C", ga._best_chord(w)
    # 低音是 A 的 F 和弦 -> 转位 F/A
    w = {5: 1.0, 9: 1.0, 0: 1.0}
    assert ga._best_chord(w, bass_pc=9) == "F/A", ga._best_chord(w, bass_pc=9)


def t_read_sheet_error():
    """read_sheet 读二进制 MIDI 时应给出可读的提示，而不是 UnicodeDecodeError。"""
    try:
        ga.read_sheet(MIDI)
    except ValueError as e:
        msg = str(e)
        assert "MIDI" in msg and "和弦" in msg, msg
    else:
        raise AssertionError("读取二进制文件应报告曲谱格式错误")


def t_gui_helper():
    dummy = types.SimpleNamespace(log=lambda *_a, **_k: None)
    sheet = gui_mod.App._load_wheel_sheet(dummy, MIDI, "chord")
    assert sheet.mode == "chord" and len(sheet.blocks) == 4, sheet.blocks
    try:
        gui_mod.App._load_wheel_sheet(dummy, MIDI, "fret")
    except ValueError as e:
        assert "品格" in str(e), e
    else:
        raise AssertionError("品格模式读 MIDI 应当报错")


def t_bar_overlap():
    # 每小节 2 秒。覆盖开头休止、长音跨小节、中间空小节和边界起音。
    notes = [(4, 9, 60), (7, 9, 64), (16, 20, 67)]  # 每拍 1 tick，按原始起止 tick 分小节
    with mock.patch.object(ga.pa, "read_midi_ticks", return_value=(1, [], notes)), \
            mock.patch.object(ga, "_best_chord", side_effect=["C", "Am", "G"]) as choose:
        _sheet, progression, _text = ga.midi_to_sheet(MIDI)
    assert choose.call_args_list == [
        mock.call({0: 4.0, 4: 1.0}, 0), mock.call({0: 1.0, 4: 1.0}, 0), mock.call({7: 4.0}, 7)]
    assert progression == ["C", "C", "Am", "Am", "G"]


def t_export():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        source = Path(tmp, "测试.MIDI")
        source.write_bytes(Path(MIDI).read_bytes())
        dest = Path(tmp, "导出.txt")
        assert gui_mod.export_chord_sheet(source, dest) == 4
        sheet, _prog, text = ga.midi_to_sheet(source)
        assert dest.read_text(encoding="utf-8") == text
        assert ga.read_sheet(dest).blocks == sheet.blocks
        before = dest.read_bytes()
        with mock.patch.object(os, "replace", side_effect=PermissionError("locked")):
            try:
                gui_mod.export_chord_sheet(source, dest)
            except PermissionError:
                pass
            else:
                raise AssertionError("写入失败时应报告错误")
        assert dest.read_bytes() == before and not list(Path(tmp).glob(".nte_*.tmp"))
        for src, dst in ((dest, dest), (source, source)):
            try:
                gui_mod.export_chord_sheet(src, dst)
            except ValueError:
                pass
            else:
                raise AssertionError("错误的输入或输出格式应拒绝导出")
        assert source.read_bytes() == Path(MIDI).read_bytes()
        # 圆盘第 4 页有含升号的转位和弦，导出后必须可以原样读回。
        with mock.patch.object(ga, "_best_chord", return_value="D/F#"):
            gui_mod.export_chord_sheet(source, dest)
        assert ga.read_sheet(dest).blocks == [("D/F#", 4.0, "4")] * 4
        assert ga.parse_sheet("page 4\nD/F#:4 # 升号与注释并存").blocks[0][0] == "D/F#"


def t_cli_fret_rejects_midi():
    p = subprocess.run([PY, os.path.join(ROOT, "guitar_auto.py"), MIDI,
                        "--mode", "fret", "--dry-run"],
                       cwd=ROOT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="replace")
    out = p.stdout or ""
    assert p.returncode != 0 and "品格" in out, (p.returncode, out)


def t_cli_export_and_loop():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp, contextlib.redirect_stdout(io.StringIO()), \
            mock.patch.object(ga, "CHORDS_FILE", str(Path(tmp, "chords.json"))), \
            mock.patch.object(ga, "send_mouse"), mock.patch.object(ga.pa, "start_panic"), \
            mock.patch.object(ga, "GuitarSender") as factory:
        source = Path(tmp, "source.mid")
        source.write_bytes(Path(MIDI).read_bytes())
        dest = Path(tmp, "sheet.txt")
        assert ga.main([str(source), "--to-sheet", str(dest), "--dry-run"]) == 0
        assert ga.read_sheet(dest).blocks == ga.midi_to_sheet(source)[0].blocks
        dest.write_text("用户原文件", encoding="utf-8")
        export = [str(source), "--dry-run", "--to-sheet"]
        assert ga.main([*export, str(dest)]) == 1
        assert dest.read_text(encoding="utf-8") == "用户原文件"
        for name in ("bad.mid", "bad.json", "no_suffix", "bad.txt.exe"):
            bad = Path(tmp, name)
            bad.write_bytes(b"original")
            assert ga.main([*export, str(bad), "--force"]) == 1
            assert bad.read_bytes() == b"original"
        assert ga.main([*export, str(dest), "--force"]) == 0
        assert dest.read_text(encoding="utf-8") == ga.midi_to_sheet(source)[2]
        assert ga.main([*export, str(source), "--force"]) == 1
        assert ga.main([str(source), "--to-sheet", str(source), "--dry-run"]) == 1
        assert ga.main([*export, str(Path(tmp, "大写.TXT"))]) == 0
        assert ga.main([str(dest), "--to-sheet", str(dest), "--dry-run", "--force"]) == 1
        # 在临时文件写好后、发布前创建同名文件，不能覆盖刚出现的目标。
        race = Path(tmp, "同名.txt")
        rename = os.rename

        def create_first(src, dst):
            race.write_bytes(b"other")
            rename(src, dst)

        with mock.patch.object(os, "rename", side_effect=create_first):
            assert ga.main([*export, str(race)]) == 1
        assert race.read_bytes() == b"other" and not list(Path(tmp).glob(".nte_*.tmp"))
        alias = Path(tmp, "alias.txt")
        os.link(source, alias)
        assert ga.main([*export, str(alias), "--force"]) == 1
        assert os.path.samefile(source, alias)
        assert source.read_bytes() == Path(MIDI).read_bytes()
        assert ga.main([str(dest), "--countdown", "0", "--window", "游戏"]) == 1  # 无校准不能实弹
        factory.assert_not_called()
        ga.save_chords({"pages": {"1": {"pos": [[i, i + 1] for i in range(6)]}}})
        first = []

        def play(events, speed, stop_evt, **kwargs):
            first.append(events[0][1:])
            factory.return_value.page = 4
            if len(first) >= 2:
                stop_evt.set()

        factory.return_value.play_events.side_effect = play
        with mock.patch.object(ga.cli_common, "playback_target", return_value=(123, mock.Mock())):
            assert ga.main([str(dest), "--loop", "--countdown", "0", "--window", "游戏"]) == 0
        assert first == [("move", "C"), ("switch", "1")], first


def main():
    for fn in (t_extract, t_best_chord, t_read_sheet_error, t_gui_helper, t_bar_overlap, t_export,
               t_cli_fret_rejects_midi, t_cli_export_and_loop):
        fn()
        print(f"[PASS] {fn.__name__}")
    print("MIDI 和弦测试全部通过")


if __name__ == "__main__":
    main()
