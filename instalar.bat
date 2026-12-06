@echo off
setlocal
cd /d "%~dp0"
set "BASE=%~dp0"
title Instalando Agente de Cortes
mkdir cache tmp bin 2>nul
set "PIP_CACHE_DIR=%BASE%cache\pip"
set "TEMP=%BASE%tmp"
set "TMP=%BASE%tmp"

echo ==== 1/5 Python ====
set "PY="
if exist "D:\Python312\python.exe" set "PY=D:\Python312\python.exe"
if defined PY goto temPy
if exist "%BASE%python\python.exe" set "PY=%BASE%python\python.exe"
if defined PY goto temPy
echo Baixando Python 3.12 (instala na pasta do projeto)...
powershell -NoProfile -Command "Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile '%TEMP%\py.exe'"
"%TEMP%\py.exe" /quiet InstallAllUsers=0 TargetDir="%BASE%python" Include_launcher=0 PrependPath=0 Include_test=0
set "PY=%BASE%python\python.exe"
if not exist "%PY%" (echo ERRO: Python nao instalou. & pause & exit /b 1)
:temPy
echo Python: %PY%

echo ==== 2/5 Ambiente virtual e bibliotecas ====
if not exist venv\Scripts\python.exe "%PY%" -m venv venv
venv\Scripts\python.exe -m pip install --upgrade pip -q
venv\Scripts\python.exe -m pip install -r requirements.txt -q
if errorlevel 1 (echo ERRO instalando bibliotecas & pause & exit /b 1)

echo ==== 3/5 FFmpeg ====
if exist ffmpeg\ goto temFF
powershell -NoProfile -Command "Invoke-WebRequest 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile '%TEMP%\ff.zip'; Expand-Archive '%TEMP%\ff.zip' -DestinationPath ffmpeg -Force"
:temFF

echo ==== 4/5 Deno (necessario pro yt-dlp ler o YouTube) ====
if exist bin\deno.exe goto temDeno
powershell -NoProfile -Command "Invoke-WebRequest 'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip' -OutFile '%TEMP%\deno.zip'; Expand-Archive '%TEMP%\deno.zip' -DestinationPath bin -Force"
:temDeno

if not exist .env copy .env.exemplo .env >nul

echo ==== 5/5 Iniciar junto com o Windows ====
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
(echo @echo off& echo start "Agente de Cortes" /min "%BASE%iniciar.bat") > "%STARTUP%\AgenteCortes.bat"

del /q "%TEMP%\*.zip" "%TEMP%\py.exe" 2>nul
echo.
echo ===========================================================
echo  PRONTO! Agora:
echo   1. Abra o .env e cole a GROQ_API_KEY e o TIKTOK_SESSIONID
echo   2. Rode testar.bat (faz 1 ciclo e para)
echo   3. Rode iniciar.bat - e ele tambem vai iniciar sozinho
echo      toda vez que voce ligar o PC.
echo ===========================================================
pause
