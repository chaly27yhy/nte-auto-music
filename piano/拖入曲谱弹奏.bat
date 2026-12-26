@echo off
rem 把 .mid / .txt 曲谱文件拖到本文件上，倒计时后自动弹奏
rem 不拖文件直接双击 = 弹 scores\twinkle.txt
cd /d "%~dp0"
set "SONG=%~1"
if not defined SONG set "SONG=scores\twinkle.txt"
echo.
echo 曲目："%SONG%"
echo 5 秒后开始。请在这 5 秒内切到游戏里的钢琴界面（F12 中途停止）。
echo.
python "piano_auto.py" "%SONG%" --countdown 5 %2 %3
echo.
pause