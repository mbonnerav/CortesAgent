@echo off
cd /d "%~dp0"
title Painel do Agente de Cortes (nao feche)
set "PYTHONIOENCODING=utf-8"
venv\Scripts\python.exe painel.py
pause
