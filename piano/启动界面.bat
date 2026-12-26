@echo off
rem 双击打开图形界面（不弹黑窗口）
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo [!] 没找到 pythonw，改用命令行窗口启动。
    python "gui.py"
    pause
    exit /b
)
start "" pythonw "gui.py"