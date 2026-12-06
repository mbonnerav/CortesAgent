@echo off
setlocal
rem Instala o Git portatil (MinGit) em bin\git e cria o repositorio do projeto.
rem Nada vai para o C: - ver docs\decisoes\ADR-001-git-em-vez-de-copias.md
cd /d "%~dp0.."
set "BASE=%CD%"
set "GIT=%BASE%\bin\git\cmd\git.exe"
mkdir tmp 2>nul
if exist "%GIT%" goto temGit
echo Baixando Git portatil (MinGit)...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $r=Invoke-RestMethod 'https://api.github.com/repos/git-for-windows/git/releases/latest'; $a=$r.assets | Where-Object { $_.name -match '^MinGit-[\d.]+-64-bit\.zip$' } | Select-Object -First 1; Invoke-WebRequest $a.browser_download_url -OutFile 'tmp\mingit.zip'; Expand-Archive 'tmp\mingit.zip' -DestinationPath 'bin\git' -Force"
del /q tmp\mingit.zip 2>nul
if not exist "%GIT%" (echo ERRO: Git nao instalou. & pause & exit /b 1)
:temGit
if exist .git goto temRepo
"%GIT%" init -b main
:temRepo
"%GIT%" config user.name >nul || "%GIT%" config --local user.name "Agente de Cortes"
"%GIT%" config user.email >nul || "%GIT%" config --local user.email "agente@local"
"%GIT%" config --local core.autocrlf false
"%GIT%" add -A
"%GIT%" status --short > tmp\git_status.txt
"%GIT%" diff --cached --quiet || "%GIT%" commit -q -m "fase 0: projeto sob Git"
"%GIT%" log --oneline -5 > tmp\git_log.txt
echo.
echo Git pronto. Ultimos commits:
type tmp\git_log.txt
timeout /t 10
