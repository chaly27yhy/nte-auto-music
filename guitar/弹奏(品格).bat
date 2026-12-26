@echo off
chcp 936 >nul
cd /d "%~dp0"
set "SONG=%~1"
if "%SONG%"=="" set "SONG=songs\fret_example.txt"
echo 品格模式：请在倒计时内切回游戏（Z 切到品格模式）；F12 急停。
python guitar_auto.py "%SONG%" --mode fret --countdown 5 %2 %3 %4 %5 %6 %7
pause