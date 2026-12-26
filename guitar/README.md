# 《异环》吉他自动弹奏

[返回工具箱](../README.md) · [钢琴与简谱格式](../piano/README.md)

吉他界面整合钢琴键、和弦圆盘和品格圆盘三种玩法。运行环境为 Windows、Python 3.8+ 和 tkinter，无第三方依赖。请保留同级的 `../piano/` 目录，其中包含公共读谱、计时和界面代码。

> **ACE 反作弊风险**　自动键鼠输入可能违反游戏规则，导致账号受限或封禁。仅在明确允许自动化的场景使用。预览、导出和弦谱及 `--dry-run` 不会发送演奏输入。圆盘实际演奏会移动系统光标、点击鼠标并按键翻页。

## 选择玩法

| 玩法 | 适用曲谱 | 输入方式 | 预览示例 |
| --- | --- | --- | --- |
| 钢琴键模式 | `.mid`、`.midi`、单音简谱 `.txt` | 36 个独立按键，适合旋律 | [小星星](../piano/scores/twinkle.txt) |
| 和弦圆盘 | `.mid`、`.midi`、和弦谱 `.txt` | 4 页共 24 个和弦，悬停选区并扫弦 | [基础和弦](songs/example.txt) · [第 2 页](songs/page2_example.txt) · [跨页](songs/crosspage.txt) |
| 品格圆盘 | 品格谱 `.txt` | 5 页品格，选定品位后扫弦 | [品格示例](songs/fret_example.txt) |

**钢琴键模式**可直接预览旋律。两种圆盘模式实际演奏前需要[校准坐标](#校准圆盘)。游戏内用 `Z` 切换和弦与品格，用 `V` 切换音色。钢琴键模式需在游戏菜单中单独选择。

## 图形界面

双击 `启动吉他界面.bat`，或从仓库根目录打开界面。后文的命令均在 `guitar/` 下运行。

```powershell
cd guitar
python gui.py
```

1. 启动时默认选中**钢琴键模式**和 [小星星](../piano/scores/twinkle.txt)。切换玩法后可以使用对应示例，或点**浏览**打开外部文件。**刷新**会重新读取候选列表。
2. 点击**试听（不按键）**查看时间轴、按键或扫弦动作。试听不发声，也不控制键鼠。圆盘模式请同时核对页码、换页时刻和校准信息。
3. 点击**扫描窗口**更新标题下拉列表。日志会报告找到的标题数量。标题框可手动输入，默认匹配「异环」。建议保留前台检查并使用能识别游戏的标题片段。
4. 选好速度和倒计时，点击**开始演奏**，在倒计时内切回游戏。圆盘的**页码**应与当前游戏页相同。演奏时请保持游戏位于前台，避免手动移动鼠标。
5. **进度条**显示本轮已用时间和总时长，格式为 `MM:SS / MM:SS`。总时长取最后一个动作的时间除以速度倍率，不含倒计时。循环时逐轮重置，正常完成保留 100%。按 **F12** 或点**停止**可中止并清零。

### 最近打开的曲谱

浏览、成功试听、开始演奏或导出时记录源文件。下拉框优先显示最近打开且仍存在的曲谱，合并 `songs/` 中的文件。钢琴键模式还会读取 `../piano/scores/`。品格模式仅列出 `.txt`，并根据谱头或首个音符排除明显属于其他玩法的文本谱。文件类型判断不明确时，可先试听检查。

最多保留 10 条路径，存放在 `%LOCALAPPDATA%\nte-auto-music\guitar_recent.json`。未设置该环境变量时使用 `~/.nte-auto-music/guitar_recent.json`。关闭界面后删除该文件即可清空吉他历史，不影响钢琴历史。

### 从 MIDI 导出和弦谱

1. 选择**和弦圆盘**，点击**浏览**并选择 `.mid` 或 `.midi`。可使用 [测试 MIDI](tests/chord_prog.mid) 验证流程。
2. 点击**导出和弦谱**，选择 `.txt` 保存位置。导出无需打开游戏或校准鼠标，日志会显示小节数和文件位置。
3. 打开导出的 UTF-8 文本，可调整 `tempo`、`pattern`、`page` 和各段拍数。重新浏览该文件并试听，确认换页和扫弦顺序。

程序读取 MIDI 的首个速度，缺省按 120 BPM 处理，每 4 拍估计一个和弦。音符按与小节重叠的时长加权，再从圆盘的 24 个候选中选择，并写入换页指令。无法判定时沿用上一和弦，开头无法判定时使用 C。变速、非四拍或旋律密集的曲谱可能需要手工调整。品格模式不支持 MIDI 配和弦。

## 键位与圆盘

### 钢琴键模式

按游戏面板的音名标注，每排从左至右为 12 个半音。标点键按美式键盘布局，低音行的最后一个键为 Enter。超出范围的音会自动按八度折回。

| 音区 | 面板音名 | 键位 |
| --- | --- | --- |
| 高音 | E5–D#6 | `1 2 3 4 5 6 7 8 9 0 - =` |
| 中音 | E4–D#5 | `Q W E R T Y U I O P [ ]` |
| 低音 | E3–D#4 | `A S D F G H J K L ; ' Enter` |

吉他面板将 MIDI 48 标为 C4，对应 `L`。钢琴简谱解析器把绝对音名 C4 解析为 MIDI 60。需要核对位置时，以 `python guitar_keys.py --mapping` 和预览中的实际按键为准。

### 校准圆盘

源码和便携包的 [chords.json](chords.json) 初始均为空页。仅源码保留 [chords.example.json](chords.example.json) 作为 2560 × 1600 的格式示例，程序不会自动加载它，便携包也不包含它。请先[校准六个扇区](../docs/quickstart.md#首次校准吉他圆盘)。分辨率、显示缩放或窗口位置改变后需要重新校准。

1. 在游戏中打开圆盘，将页码与工具中的页码对齐，点击**校准本页**。也可使用 `python guitar_auto.py --calibrate 1`。
2. 按**上方 → 右上 → 右下 → 下方 → 左下 → 左上**的顺序悬停到扇区中央。每个位置倒计时 3 秒，提示音响起时记录当前鼠标坐标。
3. 源码版将校准结果写入 Git 忽略的 `chords.local.json`，便携版写入 `guitar\chords.json`。目录不可写时改用 `%LOCALAPPDATA%\nte-auto-music\chords.json`。「环境检查」显示实际路径和已校准页，「键位/圆盘表」显示具体坐标。各页优先使用本页已有坐标，缺失时复用已校准页。跨页使用前应检查涉及的每一页。

「当前第 2 页已校准 0/6 个扇区，跨页可用名称共 24 个」表示第 2 页没有单独记录坐标，和弦名可以复用其他页的坐标。实弹前若界面提示分辨率变化或同页扇区坐标重复，建议选「否」并重新校准。不同页共用相同位置是正常的。

悬停选区后，鼠标右键下扫（`D`），左键上扫（`U`）。`T` 翻到后一页，`R` 翻到前一页。

| 和弦页 | 上方 | 右上 | 右下 | 下方 | 左下 | 左上 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | G | Am | Bm | C | D | Em |
| 2 | Cmaj7 | C7 | Cm7 | G7 | C9 | Cm9 |
| 3 | C5 | D5 | G5 | A5 | Cmaj9 | Cadd9 |
| 4 | G/B | Am7/G | D/F# | F/A | A | Dm |

| 品格页 | 上方 | 右上 | 右下 | 下方 | 左下 | 左上 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | I | II | III | IV | V | VI |
| 2 | VII | VIII | IX | X | XI | XII |
| 3 | XIII | XIV | XV | XVI | XVII | XVIII |
| 4 | XIX | XX | XXI | XXII | XXIII | XXIV |
| 5 | Zero | Zero | Zero | Zero | Zero | Zero |

## 圆盘文本谱

使用 UTF-8 编码。以下语法示例演示从第 1 页切到第 2 页。

```text
mode chord
tempo 90
pattern D-DU-UDU
page 1
G:4
page 2
Cmaj7:4
```

- `mode chord` 为和弦模式，`mode fret` 为品格模式。品格谱使用 `I:4`、`III:2` 等品格名称。两种名称不要混用。
- `tempo` 按每分钟拍数设置，默认 96。`名称:拍数` 指定每一段的长度，同一行可放多段，拍数须大于零。
- `pattern` 把 4 拍等分成若干槽位。`D-DU-UDU` 有 8 个槽位，`D` 表示下扫，`U` 表示上扫，`-` 表示留空。短段从该模式开头取相应长度。
- 第一条 `page` 指定起始页，后续 `page` 决定下一段所在的页。工具按页码差自动发送 `T` 或 `R`。跨页循环会根据上一轮的结束页计算下一轮开头需要翻动的页数。
- 行首或空白后的 `#` 开始注释。和弦名中的升号会保留，例如 `D/F#:4`。

## 命令行

### 预览与导出

以下命令不发送演奏输入。最后一条会把文本写到 `songs/chord_prog_export.txt`，如有同名文件应先更换输出名。

```powershell
python guitar_keys.py --mapping
python guitar_keys.py ../piano/scores/twinkle.txt --dry-run
python guitar_auto.py --mapping 1
python guitar_auto.py songs/crosspage.txt --dry-run
python guitar_auto.py songs/fret_example.txt --mode fret --dry-run
python guitar_auto.py tests/chord_prog.mid --to-sheet songs/chord_prog_export.txt --dry-run
```

**仅需导出时请同时指定 `--dry-run`。** 单独使用 `--to-sheet` 会在写入文件后继续进入演奏流程。`--dry-run` 不能与 `--self-test`、`--click-test`、`--key-test` 或 `--calibrate` 同用。

### 实际演奏

以下命令会在倒计时结束后发送按键或鼠标操作。圆盘示例从第 1 页开始。

```powershell
python guitar_keys.py ../piano/scores/twinkle.txt --window "异环" --countdown 5
python guitar_auto.py songs/example.txt --window "异环" --page 1 --countdown 5
python guitar_auto.py songs/fret_example.txt --mode fret --window "异环" --page 1 --countdown 5
```

| 适用模式 | 参数 | 说明 |
| --- | --- | --- |
| 全部 | `--speed`、`--countdown`、`--window` | 速度倍率、倒计时秒数和前台标题片段。CLI 默认速度 1、倒计时 3 秒，未指定标题时不检查 |
| 全部 | `--limit N`、`--loop` | 仅演奏开头 N 秒，或循环演奏 |
| 钢琴键 | `--hold`、`--sustain`、`--transpose` | 固定按住时长（默认 0.12 秒）、按实际时长、按半音移调 |
| 钢琴键 | `--melody`、`--max-notes N` | 仅保留同时起音的最高音或最高 N 个音 |
| 圆盘 | `--mode`、`--page`、`--pattern` | 指定模式、游戏当前页和扫弦节奏 |
| 圆盘 | `--hover`、`--switch-lead`、`--click-hold` | 悬停延时、翻页提前量、鼠标按下时长，默认 0.05、0.45、0.02 秒 |
| 和弦圆盘 | `--to-sheet PATH` | 将 MIDI 配和弦结果写入文本文件 |

## 排查与自测

- **第一下仍是旧和弦**时，核对坐标并适当增加 `--hover`。**翻页滞后**时，确认起始页，降低速度或调整 `--switch-lead`。
- **品格谱无法预览**时，确认文件是文本并含 `mode fret`。旋律类 MIDI 请切到钢琴键模式，自动配和弦请切到和弦圆盘。
- **无法开始**时，使用「环境检查」核对前台标题、权限级别和校准页。建议在普通权限下运行。
- `弹奏(键位).bat`、`弹奏示范.bat`、`弹奏(品格).bat` 和 `测试鼠标.bat` 会产生真实输入。`校准和弦.bat` 会记录鼠标位置并写入坐标。
- **`检查跨页.bat` 与 `_live_check.py` 是实机检查工具**，会演奏并定时截取桌面。使用前请关闭敏感窗口，截图和报告保存在 `_check/`。它们不属于下方自测流程。

```powershell
python tests\run_all.py
```

自测覆盖键位与页面、示范谱预览、跨页动作、MIDI 配和弦与导出、界面队列及错误处理。鼠标测试仅在能确认焦点和落点的专用窗口内运行，在 CI 或无交互桌面时输出 `SKIP`。
