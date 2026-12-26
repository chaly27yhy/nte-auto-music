@echo off
chcp 936 >nul
cd /d "%~dp0"
echo ============================================
echo  跨页演奏实机检查（将实际演奏并截取桌面）
echo  请先打开异环的吉他页面（和弦模式、第 1 页）
echo  脚本会等 2 秒，然后自动弹 songs\crosspage.txt
echo  同时每 0.8 秒截一张图到 _check 目录
echo ============================================
echo.
python _live_check.py %*
echo.
echo 检查结束，截图和 report.txt 在 _check 目录里。
pause