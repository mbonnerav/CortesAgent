@echo off
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"
set "TEMP=%~dp0tmp"
set "TMP=%~dp0tmp"
set "SE_CACHE_PATH=%~dp0cache\selenium"
set "PYTHONIOENCODING=utf-8"
venv\Scripts\python.exe agente.py --uma-vez
pause
