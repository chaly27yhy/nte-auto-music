@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
echo 跨页检查默认实弹，请在 2 秒内切回游戏的和弦模式第 1 页。F12 急停。
echo 加 --dry-run 仅预览。实弹完成后在 _check 目录记录动作时间，不采集屏幕内容。
python "%~dp0_live_check.py" %*
set "rc=%errorlevel%"
pause
exit /b %rc%
