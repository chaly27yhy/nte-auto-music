# 《异环》钢琴与吉他自动弹奏工具箱

在 Windows 上把 MIDI 或文本曲谱转换为《异环》的键盘、鼠标演奏动作。项目使用 **Python 3.8+ 标准库**，提供 **tkinter 图形界面**和命令行（CLI），无需安装第三方包。

**[钢琴使用指南](piano/README.md) · [吉他使用指南](guitar/README.md) · [B 站实录一](https://www.bilibili.com/video/BV1fqJi6HE98/) · [B 站实录二](https://www.bilibili.com/video/BV1tKsQ64Eoh/)**

| 乐器与玩法 | 输入文件 | 演奏方式 |
| --- | --- | --- |
| 钢琴 · 36 键 | MIDI、简谱 `.txt` | 三排字母键配合 `Shift` 和 `Ctrl` 覆盖 36 个半音，支持自动选择音域 |
| 吉他 · 钢琴键 | MIDI、简谱 `.txt` | E3 至 D#6 共 36 个独立键，适合单音旋律 |
| 吉他 · 和弦圆盘 | MIDI、和弦谱 `.txt` | 4 页共 24 个和弦，支持自动配和弦、翻页、扫弦和导出文本谱 |
| 吉他 · 品格圆盘 | 品格谱 `.txt` | 在 5 页中选择 I 至 XXIV 或 Zero，再按节奏扫弦 |

> **ACE 反作弊风险**　自动按键和鼠标操作可能被游戏或 ACE 等反作弊系统判定为违规，导致账号受限或封禁。请遵守游戏规则，仅在明确允许自动化的场景使用。只需查看曲谱时，可使用界面的「试听」或命令行 `--dry-run`，两者都不会发送演奏输入。

## 快速开始

1. 在 Windows 上安装带 Tcl/Tk 的 [Python](https://www.python.org/downloads/windows/)。执行 `python -m tkinter` 应能打开测试窗口，确认后关闭即可。
2. 保留 `piano/` 与 `guitar/` 的相邻目录结构。吉他会复用钢琴的读谱、计时和界面组件。
3. 双击 `piano/启动界面.bat` 或 `guitar/启动吉他界面.bat`。也可以在仓库根目录执行下面任意一条命令。

```powershell
python piano/gui.py
python guitar/gui.py
```

第一次使用可选钢琴的 [小星星](piano/scores/twinkle.txt) 或吉他的 [示范和弦谱](guitar/songs/example.txt)，点击**试听**查看时间轴和预计时长。试听只显示解析结果，不播放音频。

实际演奏前先在游戏内打开对应乐器。点击**扫描窗口**，从下拉列表选择游戏标题，也可手动输入稳定的标题片段。圆盘模式还需校准扇区并核对起始页。点击开始后，在倒计时内切到游戏。**F12** 或界面上的**停止**可中止演奏。

进度条按当前速度显示本轮的已用时间和总时长。曲谱下拉框将最近打开且仍存在的文件放在前面。吉他会按玩法筛选，和弦圆盘选中 MIDI 后可点击**导出和弦谱**另存为 UTF-8 文本。

## 在命令行预览

以下命令均从仓库根目录运行，无需打开游戏。示例中的 MIDI 由测试脚本生成。

```powershell
python piano/piano_auto.py piano/scores/twinkle.txt --dry-run
python guitar/guitar_keys.py piano/scores/twinkle.txt --dry-run
python guitar/guitar_auto.py guitar/tests/chord_prog.mid --dry-run
python guitar/guitar_auto.py guitar/songs/fret_example.txt --mode fret --dry-run
```

## 数据与隐私

- 每个界面最多保留 10 条最近曲谱路径，分别存放在 `%LOCALAPPDATA%\nte-auto-music` 下的 `piano_recent.json` 和 `guitar_recent.json`。未设置该环境变量时回退到 `~/.nte-auto-music`。关闭界面后删除相应文件即可清空记录。
- 窗口扫描只更新本次会话的候选标题。吉他圆盘校准会更新 [guitar/chords.json](guitar/chords.json)。实机检查脚本会截取桌面，输出目录 `guitar/_check/` 已被 Git 忽略。
- 仓库只附文本示例和程序生成的测试 MIDI，不附第三方 MIDI 曲库。请使用有权使用的曲谱，并在分享前检查路径、截图及曲谱授权。

## 本地自测

从仓库根目录在 PowerShell 中依次运行。

```powershell
cd piano
python tests\run_all.py
cd ..\guitar
python tests\run_all.py
cd ..
```

自测覆盖读谱、映射、计时、最近曲谱、GUI、MIDI 导出和错误处理，不需要启动游戏。真实键鼠测试会尝试在专用窗口内验证输入。设置 `$env:CI = "true"` 后，或没有可用交互桌面、无法确认窗口焦点时，这些测试会输出 `SKIP`。其他断言继续执行，失败时返回非零退出码。

[Windows CI](.github/workflows/tests.yml) 在推送、拉取请求和手动触发时，使用 Python 3.12 分别运行两套自测。

## 许可

项目代码采用 [MIT License](LICENSE)。游戏名称及相关标识归各自权利人所有。
