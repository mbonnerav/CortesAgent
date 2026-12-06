@echo off
rem Roda UMA vez. Cria 2 tarefas do Windows: abre o agente quando voce entra no PC e confere a cada 10 min se ele esta vivo.
cd /d "%~dp0"
schtasks /create /f /tn "AgenteCortes" /sc onlogon /delay 0001:00 /tr "\"%~dp0iniciar.bat\""
schtasks /create /f /tn "AgenteCortesVigia" /sc minute /mo 10 /tr "\"%~dp0venv\Scripts\pythonw.exe\" \"%~dp0vigia.py\""
echo.
echo Pronto. Para remover: schtasks /delete /tn AgenteCortes /f   e   schtasks /delete /tn AgenteCortesVigia /f
pause
