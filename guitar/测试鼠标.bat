@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
echo 测试会实际点击一次，请用 --window "游戏标题" 指定前台窗口。F12 急停。
python "%~dp0guitar_auto.py" --click-test %*
set "rc=%errorlevel%"
pause
exit /b %rc%
