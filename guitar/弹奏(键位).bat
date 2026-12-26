@echo off
chcp 936 >nul
cd /d "%~dp0"
set "SONG=%~1"
if "%SONG%"=="" set "SONG=..\piano\scores\twinkle.txt"
echo 请在倒计时内切回游戏的吉他钢琴键模式；F12 急停。
python "guitar_keys.py" "%SONG%" --countdown 5 %2 %3 %4 %5 %6 %7
pause