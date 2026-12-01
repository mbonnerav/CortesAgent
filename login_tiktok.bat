@echo off
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"
set "PYTHONIOENCODING=utf-8"
venv\Scripts\python.exe login_tiktok.py
pause
