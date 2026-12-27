# -*- mode: python ; coding: utf-8 -*-
"""Windows onedir。程序模块进 PYZ，外部曲谱与可写校准文件放在 EXE 旁。"""

from pathlib import Path
from runpy import run_path
from shutil import copyfile

from PyInstaller.utils.win32 import versioninfo as vi

ROOT = Path(SPECPATH)
NAME = "NTE-Auto-Music"

# 复用启动器中的版本和中文标题，Windows 文件属性与界面保持一致。
launcher = run_path(str(ROOT / "launcher.py"))
version = launcher["VERSION"]
numbers = (tuple(map(int, version.split("."))) + (0, 0, 0, 0))[:4]
details = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        vi.StringFileInfo([vi.StringTable("080404B0", [
            vi.StringStruct("FileDescription", launcher["TITLE"]),
            vi.StringStruct("FileVersion", version),
            vi.StringStruct("OriginalFilename", NAME + ".exe"),
            vi.StringStruct("ProductName", NAME),
            vi.StringStruct("ProductVersion", version),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [0x0804, 1200])]),
    ],
)

# 两个 GUI 用完整模块名导入。保留原脚本的顶层导入方式，兼容独立运行。
a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT), str(ROOT / "piano"), str(ROOT / "guitar")],
    hiddenimports=["piano.gui", "guitar.gui", "piano_auto", "gui_common", "cli_common",
                   "guitar_auto", "guitar_keys", "wheel_calibration", "tkinter", "tkinter.ttk"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    name=NAME,
    version=details,
    exclude_binaries=True,
    contents_directory="_internal",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)

# PyInstaller 6 的 datas 默认放进 _internal。只在收集完毕后复制发行清单，
# 避免用户自己添加的曲谱、桌面截图、历史记录及本机校准坐标进入 ZIP。
output = Path(DISTPATH) / NAME
examples = {
    "piano/scores": ("birthday.txt", "jingle_bells.txt", "ode_to_joy.txt", "twinkle.txt"),
    "guitar/songs": ("crosspage.txt", "example.txt", "fret_example.txt", "page2_example.txt"),
}
for folder, files in examples.items():
    (output / folder).mkdir(parents=True, exist_ok=True)
    for filename in files:
        copyfile(ROOT / folder / filename, output / folder / filename)
# 构建者可能已在源码目录校准过。始终新建空页，不复制 chords.json 或 chords.example.json。
(output / "guitar/chords.json").write_text('{"pages": {}}\n', encoding="utf-8")
