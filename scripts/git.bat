@echo off
rem Atalho para o Git portatil do projeto. Ex.: scripts\git.bat log --oneline
"%~dp0..\bin\git\cmd\git.exe" -C "%~dp0.." %*
