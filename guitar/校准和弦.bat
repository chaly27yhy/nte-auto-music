@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
python "%~dp0guitar_auto.py" --calibrate 1 %*
set "rc=%errorlevel%"
pause
exit /b %rc%
