@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
echo 吉他钢琴键模式。请用 --window "游戏标题" 指定前台窗口，或用 --dry-run 静音预览。F12 急停。
python "%~dp0guitar_keys.py" --default-song "%~dp0..\piano\scores\twinkle.txt" --countdown 5 %*
set "rc=%errorlevel%"
pause
exit /b %rc%
