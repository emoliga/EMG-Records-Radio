@echo off
title Mi radio
cd /d "%~dp0"
echo Abriendo la radio...
if not exist ".venv\Scripts\pythonw.exe" py -3 -m venv .venv
".venv\Scripts\python.exe" -c "import mutagen, segno" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo No se ha podido preparar la radio.
  pause
  exit /b 1
)
rem Sin ventana. Se apaga desde la pagina: Configuracion, Apagar la radio.
start "" ".venv\Scripts\pythonw.exe" servidor.py %*
