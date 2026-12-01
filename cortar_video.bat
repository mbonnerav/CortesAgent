@echo off
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"
set "TEMP=%~dp0tmp"
set "TMP=%~dp0tmp"
set "PYTHONIOENCODING=utf-8"
title Corte sob demanda
if "%~1"=="" (
  venv\Scripts\python.exe cortar_video.py
) else (
  venv\Scripts\python.exe cortar_video.py %*
)
pause
