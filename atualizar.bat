@echo off
cd /d "%~dp0"
set "PIP_CACHE_DIR=%~dp0cache\pip"
venv\Scripts\python.exe -m pip install -U -r requirements.txt -q
echo Atualizado.
timeout /t 5
