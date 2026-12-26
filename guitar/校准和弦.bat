@echo off
chcp 936 >nul
cd /d "%~dp0"
python guitar_auto.py --calibrate 1
pause
