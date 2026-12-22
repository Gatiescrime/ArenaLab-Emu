@echo off
setlocal
cd /d "%~dp0"
set "PY=%CD%\local\venv\Scripts\pythonw.exe"
if not exist "%PY%" (
  echo Installation requise. Consulter README.md, puis executer Installer.ps1.
  pause
  exit /b 1
)
start "" "%PY%" -B -X utf8 "%CD%\app.py" --profile play --app com.supercell.clashroyale
