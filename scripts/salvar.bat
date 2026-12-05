@echo off
rem Salva um ponto no Git com a mensagem que estiver em tmp\commit_msg.txt (usado pelo Claude).
rem Para salvar voce mesmo com mensagem: scripts\commit.bat "o que mudou"
setlocal
cd /d "%~dp0.."
set "GIT=%CD%\bin\git\cmd\git.exe"
if not exist tmp\commit_msg.txt (echo Sem tmp\commit_msg.txt & timeout /t 5 & exit /b 1)
"%GIT%" add -A
"%GIT%" commit -q -F tmp\commit_msg.txt
"%GIT%" log --oneline -5 > tmp\git_log.txt
"%GIT%" status --short > tmp\git_status.txt
del /q tmp\commit_msg.txt
type tmp\git_log.txt
timeout /t 5
