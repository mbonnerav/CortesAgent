@echo off
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"
set "TEMP=%~dp0tmp"
set "TMP=%~dp0tmp"
set "PYTHONIOENCODING=utf-8"
title Teste de cortes (nao posta nada)
venv\Scripts\python.exe testar_cortes.py %*
pause
