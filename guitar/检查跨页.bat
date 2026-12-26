@echo off
chcp 936 >nul
cd /d "%~dp0"
echo ============================================
echo  跨页演奏实机检查（将实际演奏，按 F12 停止）
echo  请先打开异环的吉他页面（和弦模式、第 1 页）
echo  请在 2 秒内切回游戏，默认演奏 songs\crosspage.txt
echo  只记录动作时间，不采集屏幕内容
echo ============================================
echo.
python _live_check.py %*
echo.
echo 完成演奏后可在 _check 目录查看 report.txt。
pause