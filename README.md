# 《异环》钢琴与吉他自动弹奏工具箱

在 Windows 上打开一份 MIDI 或文本曲谱，先看音符、按键和时间轴，再决定是否在《异环》中演奏。**v1.1.0** 支持 Windows x64，便携版解压即用，无需安装 Python。

**v1.1.0 主要更新**：统一 9 个 `.bat` 为 UTF-8 无 BOM 并完整转发全部参数（不再截断 `--dry-run` / `--window`）；命令行实弹与测试默认要求 `--window`、钢琴 `--self-test` 尊重倒计时；圆盘点击前重读光标位置（偏离超 2 像素停止）；拒绝纯休止或无扫弦动作循环；只读安装目录独立隔离校准文件；MIDI 解析严格校验头长、格式与截断边界；移除 GUI 多线程 `redirect_stdout`，钢琴界面改用队列轮询并统一 `enable_tk_scaling` 与 `0.05s` 按键时长下限；`--to-sheet` 强制 `.txt` 并默认拒覆写（新增 `--force`）；CI Actions 固定 commit SHA。

**[下载 Windows 便携版 ZIP](https://github.com/chaly27yhy/nte-auto-music/releases/latest/download/NTE-Auto-Music-win64.zip)** · [下载 SHA256SUMS.txt](https://github.com/chaly27yhy/nte-auto-music/releases/latest/download/SHA256SUMS.txt) · [所有版本](https://github.com/chaly27yhy/nte-auto-music/releases)

> **ACE 反作弊风险**　自动按键、移动鼠标和点击可能违反游戏规则，导致账号受限或封禁。仅在明确允许自动化的场景使用。不确定时，停在「试听」或「导出和弦谱」即可。**试听是静音预览**，不会发送演奏输入。实际演奏中按 **F12** 可停止。

## 从这里开始

| 我想做什么 | 去哪里看 |
| --- | --- |
| 第一次解压，确认示例能读，学会停下来 | [零基础上手](docs/quickstart.md) |
| 查 36 键、选吉他玩法、写简谱、把 MIDI 导出为和弦谱 | [完整使用指南](docs/guide.md) |
| 双击打不开、扫描不到窗口、圆盘点偏、清理记录 | [常见问题与排障](docs/troubleshooting.md) |

## 便携版快速开始

1. 下载 **`NTE-Auto-Music-win64.zip`**，右键选择「全部解压」。保留整个 `NTE-Auto-Music` 文件夹，尤其是 EXE 旁的 `_internal`。发布页的 `Source code` 是给开发者的源码。
2. 双击 **`NTE-Auto-Music.exe`**，点 **新手一键试听**，立即查看钢琴示例 [twinkle.txt](piano/scores/twinkle.txt) 前 10 秒的时间轴。全曲共 **42 个音符**，无需打开游戏。
3. 钢琴和吉他界面都已选好示例，点 **试听（不按键）** 即可。想看吉他扫弦，切到「和弦圆盘」试听 [example.txt](guitar/songs/example.txt)。
4. 确认规则允许后，进入游戏对应乐器界面，点「扫描窗口」并选中游戏标题。吉他圆盘首次实弹前请先[校准并验证六个扇区](docs/quickstart.md#首次校准吉他圆盘)。点「开始弹奏」或「开始演奏」，在倒计时结束前切回游戏。前台检查会锁定这个窗口，切到同名窗口也会停止。

**吉他圆盘只需校准一页。** 先试「按窗口自动估算」。若位置不准，点「2 点快速校准（上 + 下）」，依次指向上方和下方，各按一次 F8。也可逐点记录或只修正一个扇区。点「验证圆盘（仅悬停）」确认光标依次落在六格中心（仅移动不会变粉，实际演奏时左键静默选区、移回内圈后扫弦），再点「保存校准」。和弦、品格的所有页共用这六点。能读取游戏客户区时，坐标会随窗口移动。校准不截屏，也不读取游戏内存。

**默认用普通用户权限启动。** 两个界面均显示当前权限。若游戏权限更高，Windows 的用户界面权限隔离（UIPI）可能阻止输入。工具会在实弹前暂停，确认需要时才选择「以管理员身份重启（UAC）」。取消会保留原窗口，重启后需手动开始。「无法确认」表示权限未知，工具不会自动提权。[权限排障](docs/troubleshooting.md#管理员权限与-uac)

已选好乐器时，也可直接双击 `启动钢琴界面.bat` 或 `启动吉他界面.bat`。两个快捷入口都只打开界面。下载链接指向最新正式版，若尚无附件，请查看[发布页与校验说明](docs/troubleshooting.md#下载与校验)。

## 一份谱子能怎么玩

| 乐器与玩法 | 可以打开 | 主要功能与示例 |
| --- | --- | --- |
| 钢琴 · 36 键 | MIDI、简谱 `.txt` | 三排字母键配合 `Shift` / `Ctrl`。MIDI 可自动选音域、只保留旋律。[钢琴示例](piano/scores/ode_to_joy.txt) |
| 吉他 · 钢琴键模式 | MIDI、简谱 `.txt` | 36 个独立键，适合旋律。可移调、调节长音，无需鼠标校准。[共用简谱](piano/scores/twinkle.txt) |
| 吉他 · 和弦圆盘 | MIDI、和弦谱 `.txt` | 4 页共 24 个和弦。能估算和弦、导出文本、自动翻页和扫弦。[跨页示例](guitar/songs/crosspage.txt) |
| 吉他 · 品格圆盘 | 品格谱 `.txt` | 5 页覆盖 I 至 XXIV 和 Zero。按指定节奏扫弦。[品格示例](guitar/songs/fret_example.txt) |

两套界面都有前台窗口检查、进度条和最近曲谱列表。历史与校准的存放位置见[数据与隐私](docs/guide.md#最近曲谱与隐私)。

## 界面与实录

| 钢琴界面 | 吉他界面 |
| --- | --- |
| ![钢琴界面，显示小星星前 10 秒的时间轴、前台窗口和权限](docs/screenshots/piano-gui.png) | ![吉他界面，显示圆盘自动估算、两点校准、悬停验证与试听时间轴](docs/screenshots/guitar-gui.png) |

[B 站实录一](https://www.bilibili.com/video/BV1fqJi6HE98/) · [B 站实录二](https://www.bilibili.com/video/BV1tKsQ64Eoh/)

## 从源码运行

使用带 Tcl/Tk 的 Windows [Python](https://www.python.org/downloads/windows/)，推荐 3.12 x64。应用运行时只用标准库。保留相邻的 `piano/` 与 `guitar/` 目录，以下命令均在仓库根目录的 PowerShell 中执行，按需选择一条。

```powershell
python launcher.py                # 选择乐器
python launcher.py --piano        # 直接打开钢琴
python launcher.py --guitar       # 直接打开吉他
python launcher.py --self-check   # 无界面离线自检，成功返回 0
```

原有的 `python piano/gui.py`、`python guitar/gui.py` 和各乐器 CLI 仍可单独使用。便携版 EXE 也识别上面三个启动参数。要在终端查看时间轴，可用源码版的 `--dry-run`。

```powershell
python piano/piano_auto.py piano/scores/twinkle.txt --dry-run
python guitar/guitar_keys.py piano/scores/twinkle.txt --dry-run
python guitar/guitar_auto.py guitar/songs/crosspage.txt --dry-run
python guitar/guitar_auto.py guitar/songs/fret_example.txt --mode fret --dry-run
```

命令行实弹和测试默认需要 `--window "异环"` 或其他匹配游戏标题的片段。显式指定 `--ignore-focus` 会取消标题匹配和窗口锁定，存在误操作风险。`--dry-run` 不能与 `--self-test`、`--click-test`、`--key-test` 或 `--calibrate` 同用。吉他 MIDI 导出可搭配 `--to-sheet 新文件.txt`，覆盖已有文本文件需显式加 `--force`。更多参数见[钢琴命令行手册](https://github.com/chaly27yhy/nte-auto-music/blob/main/piano/README.md)和[吉他命令行手册](https://github.com/chaly27yhy/nte-auto-music/blob/main/guitar/README.md)。

## 本地验证与构建

从源码根目录执行。`CI=true` 会跳过需要真实键鼠输入的测试，解析、映射、导出和 GUI 检查仍会运行。

```powershell
$env:CI = "true"
python piano/tests/run_all.py
python guitar/tests/run_all.py
python tests/test_launcher.py
python launcher.py --self-check
```

只有制作便携包才需要 PyInstaller。以下示例在独立虚拟环境中安装构建依赖，已有环境可直接传给 `-Python`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "pyinstaller==6.22.3"
.\tools\build_portable.ps1 -Python .\.venv\Scripts\python.exe
```

产物是 `dist/NTE-Auto-Music-win64.zip` 和 `dist/SHA256SUMS.txt`。[Release 工作流](https://github.com/chaly27yhy/nte-auto-music/actions/workflows/release.yml)会在 Windows 上测试、打包、核验哈希，再从 ZIP 解压运行 EXE 自检。手动运行只生成可下载的 Artifact。推送的标签必须与 `v` 加 `launcher.VERSION` 完全一致。全部检查通过后，发布任务才会创建 Release 并附上这两个文件。

如果 PowerShell 提示脚本未签名，请保留系统的执行策略。可在信任的本地工作目录检出源码后构建，也可在 GitHub Actions 中手动运行 **Windows portable release**。便携版用户无需运行构建脚本。

## 许可

代码采用 [MIT License](LICENSE)。游戏名称及相关标识归各自权利人所有。请只导入、演奏和分享有权使用的曲谱。

[茶理的小站](https://chaly27yhy.github.io/chaly27-site/) · [《异环》离线知识助手](https://chaly27yhy.github.io/nte-rag/)
