"""《异环》钢琴与吉他自动弹奏工具箱的源码及 Windows 便携版入口。"""

import argparse
import sys
from pathlib import Path


TITLE = "《异环》钢琴与吉他自动弹奏工具箱"
VERSION = "1.1.0"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=TITLE, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--piano", action="store_true", help="直接打开钢琴界面")
    mode.add_argument("--guitar", action="store_true", help="直接打开吉他界面")
    mode.add_argument("--self-check", action="store_true", help="离线检查模块和示例谱，不打开窗口")
    return parser.parse_args(argv)


def load_guis():
    # 两个 gui.py 必须使用完整模块名。吉他模块还会在创建首个窗口前设置 DPI 感知。
    from piano import gui as piano
    from guitar import gui as guitar

    return piano, guitar


def self_check():
    """沿用 GUI 的实际资源路径和解析器，只生成时间轴，不创建 Tk 或输入设备。"""
    try:
        piano, guitar = load_guis()
        scores, songs = Path(piano.SCORES), Path(guitar.SONGS)
        for folder in (scores, songs):
            if not folder.is_dir():
                raise FileNotFoundError(f"缺少曲谱目录：{folder}")

        notes, base = piano.pa.read_score(scores / "twinkle.txt", 48)
        if not piano.pa.build_actions(notes, base, 0.08, False):
            raise ValueError("钢琴示例没有音符")
        if not guitar.gk.build_actions(notes, 0.12, False):
            raise ValueError("吉他钢琴键示例没有动作")
        for name, mode in (("example.txt", "chord"), ("fret_example.txt", "fret")):
            sheet = guitar.ga.read_sheet(songs / name)
            if sheet.mode != mode or not guitar.ga.build_events(sheet):
                raise ValueError(f"圆盘示例无效：{name}")
        guitar.ga.load_chords()  # 未校准时允许空页，不执行校准或写入用户数据。
    except Exception as exc:
        if sys.stderr is not None:
            print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    if sys.stdout is not None:  # Windows 无控制台 EXE 只有退出码。
        print(f"[OK] {TITLE} v{VERSION} 离线自检通过")
    return 0


def choose_instrument():
    import tkinter as tk
    from piano.gui_common import enable_tk_scaling

    root = tk.Tk()
    root.withdraw()
    left, top, width, height = enable_tk_scaling(root)
    root.title(TITLE)
    root.resizable(False, False)
    chosen = None

    def choose(name):
        nonlocal chosen
        chosen = name
        root.destroy()

    bg = "#f6f8fb"
    font = "Microsoft YaHei UI"
    body = tk.Frame(root, bg=bg, padx=26, pady=22)
    body.pack(fill="both", expand=True)
    body.columnconfigure((0, 1), weight=1, uniform="instrument")
    tk.Label(body, text="选择乐器", font=(font, 18, "bold"), bg=bg, fg="#142b46").grid(
        row=0, column=0, sticky="w")
    tk.Label(body, text=f"NTE   /   v{VERSION}", font=("Segoe UI", 10, "bold"),
             bg=bg, fg="#50657e").grid(row=0, column=1, sticky="e")
    tk.Label(body, text="先试听再实弹。已备好示例谱，试听只显示时间轴，不发声、不操作键鼠。",
             font=(font, 10), bg=bg, fg="#42566f").grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(5, 18))

    choices = (
        ("piano", "钢琴", "36 键  ·  简谱与 MIDI", "#2455a4", "#19427f"),
        ("guitar", "吉他", "钢琴键  ·  和弦  ·  品格", "#08746e", "#065a55"),
    )
    for i, (name, title, detail, color, active) in enumerate(choices):
        button = tk.Button(
            body, text=title, command=lambda n=name: choose(n), font=(font, 15, "bold"),
            fg="white", bg=color, activeforeground="white", activebackground=active,
            relief="flat", borderwidth=0, cursor="hand2", pady=13, takefocus=True)
        button.grid(row=2, column=i, sticky="ew", padx=(0, 7) if i == 0 else (7, 0))
        button.bind("<Return>", lambda event: event.widget.invoke())
        tk.Label(body, text=detail, bg=bg, fg="#42566f", font=(font, 10)).grid(
            row=3, column=i, pady=(7, 19))

    preview = tk.Button(body, text="新手一键试听", command=lambda: choose("preview"),
                        font=(font, 11, "bold"), fg="#19427f", bg="#e2edff",
                        relief="flat", borderwidth=0, cursor="hand2", pady=7)
    preview.grid(row=4, column=0, sticky="ew", padx=(0, 7), pady=(0, 16))
    preview.bind("<Return>", lambda event: event.widget.invoke())
    tk.Label(body, text="钢琴示例 · 前 10 秒 · 静音", bg=bg,
             fg="#42566f", font=(font, 10)).grid(row=4, column=1, pady=(0, 16))

    warning = tk.Frame(body, bg="#fff0d8", padx=13, pady=10)
    warning.grid(row=5, column=0, columnspan=2, sticky="ew")
    tk.Label(warning, text="ACE 反作弊风险", bg="#fff0d8", fg="#85410c",
             font=(font, 10, "bold")).pack(anchor="w")
    tk.Label(warning, text="自动操作可能导致账号受限或封禁。仅在规则明确允许时使用。\n"
             "实际演奏时请保持游戏在前台，按 F12 可停止。",
             justify="left", bg="#fff0d8", fg="#693c18", font=(font, 10)).pack(anchor="w")

    root.bind("<Escape>", lambda event: root.destroy())
    root.update_idletasks()
    max_width, max_height = root.maxsize()
    w, h = min(root.winfo_reqwidth(), max_width), min(root.winfo_reqheight(), max_height)
    x, y = left + (width - w) // 2, top + (height - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.deiconify()
    root.mainloop()
    return chosen


def main(argv=None):
    from piano.cli_common import configure_utf8

    configure_utf8()
    args = parse_args(argv)
    if args.self_check:
        return self_check()
    piano, guitar = load_guis()
    if args.piano:
        instrument = "piano"
    elif args.guitar:
        instrument = "guitar"
    else:
        instrument = choose_instrument()
    if instrument == "preview":
        return piano.main(quick_preview=True)
    if instrument == "piano":
        return piano.main()
    if instrument == "guitar":
        return guitar.main() or 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
