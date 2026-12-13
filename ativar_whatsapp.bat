@echo off
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set /p CHAVE=Cole a apikey que o CallMeBot mandou no WhatsApp e aperte Enter: 
venv\Scripts\python.exe ativar_whatsapp.py 5563992271665 %CHAVE%
pause
