@echo off
setlocal
rem Copia o agente para D:\CortesAgent (pasta definitiva) e acerta caminhos e inicio automatico.
rem A pasta atual NAO e apagada: ela e o plano de volta.
pushd "%~dp0.."
set "SRC=%CD%"
popd
set "DST=D:\CortesAgent"
title Migrando Agente de Cortes para %DST%
if /i "%SRC%"=="%DST%" (echo Ja estou em %DST%. & pause & exit /b 1)
if exist "%DST%\agente.py" (echo ERRO: %DST% ja tem um agente. Nada foi feito. & pause & exit /b 1)
mkdir "%DST%\tmp" 2>nul
echo Copiando %SRC% para %DST% ...
robocopy "%SRC%" "%DST%" /E /XD backup_20261121 backup_20261122 backup_20261124 __pycache__ "%SRC%\tmp" /R:2 /W:2 /NFL /NDL /NP /LOG:"%DST%\tmp\robocopy.txt"
set "RC=%ERRORLEVEL%"
echo robocopy=%RC% > "%DST%\tmp\migracao.txt"
if %RC% GEQ 8 (echo ERRO na copia, veja %DST%\tmp\robocopy.txt & pause & exit /b 1)
if exist "%DST%\docs\LEIA-ME-antigo.txt" del /q "%DST%\LEIA-ME.txt"
"%DST%\venv\Scripts\python.exe" "%DST%\ferramentas\corrigir_caminhos.py" "%DST%\dados\agente.db" "%SRC%" "%DST%" >> "%DST%\tmp\migracao.txt" 2>&1
echo Separando segredos do config.yaml para .env ...
"%DST%\venv\Scripts\python.exe" "%DST%\ferramentas\extrair_segredos.py" "%DST%" >> "%DST%\tmp\migracao.txt" 2>&1
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
(echo @echo off& echo start "Agente de Cortes" /min "%DST%\iniciar.bat") > "%STARTUP%\AgenteCortes.bat"
echo startup=%STARTUP%\AgenteCortes.bat >> "%DST%\tmp\migracao.txt"
echo.
type "%DST%\tmp\migracao.txt"
echo.
echo PRONTO. Agora rode %DST%\scripts\git_instalar.bat e depois %DST%\iniciar.bat
timeout /t 15
