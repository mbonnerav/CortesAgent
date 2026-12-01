@echo off
cd /d "%~dp0"
title Agente de Cortes (pode minimizar - nao feche)
set "PATH=%~dp0bin;%PATH%"
set "TEMP=%~dp0tmp"
set "TMP=%~dp0tmp"
set "SE_CACHE_PATH=%~dp0cache\selenium"
set "PIP_CACHE_DIR=%~dp0cache\pip"
set "PYTHONIOENCODING=utf-8"
start "Painel" /min venv\Scripts\python.exe painel.py --sem-abrir
:loop
venv\Scripts\python.exe agente.py
echo Agente parou. Reiniciando em 30s... (feche esta janela para desligar)
timeout /t 30 >nul
goto loop
