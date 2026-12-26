@echo off
chcp 936 >nul
cd /d "%~dp0"
set "CH=%~1"
if "%CH%"=="" set "CH=G"
python guitar_auto.py --click-test "%CH%" %2 %3 %4 %5
pause