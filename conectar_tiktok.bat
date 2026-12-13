@echo off
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
venv\Scripts\python.exe conectar_tiktok.py
pause
