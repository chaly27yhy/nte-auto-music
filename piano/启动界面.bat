@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
where pythonw >nul 2>nul
if errorlevel 1 goto console
start "" pythonw "%~dp0gui.py" %*
exit /b %errorlevel%
:console
echo 没找到 pythonw，改用命令行窗口启动。
python "%~dp0gui.py" %*
set "rc=%errorlevel%"
pause
exit /b %rc%
