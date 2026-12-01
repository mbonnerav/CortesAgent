@echo off
rem Salva um "ponto de salvamento": scripts\commit.bat "o que mudou"
setlocal
set "GIT=%~dp0..\bin\git\cmd\git.exe"
"%GIT%" -C "%~dp0.." add -A
"%GIT%" -C "%~dp0.." commit -m %1
"%GIT%" -C "%~dp0.." log --oneline -5 > "%~dp0..\tmp\git_log.txt"
