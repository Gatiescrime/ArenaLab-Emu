@echo off
setlocal
cd /d "%~dp0"
where pwsh.exe >nul 2>nul
if errorlevel 1 (
  echo Installer PowerShell 7 et Python 3.13 x64 avec Tcl/Tk, puis reessayer.
  pause
  exit /b 1
)
echo ArenaLab Emu 0.3.0 - Windows x64 - AOSP et Google Play
echo Les dependances et images Android seront installees dans local.
echo Licence du SDK Android https://developer.android.com/studio/terms
choice /C ON /N /M "Apres lecture, acceptez-vous cette licence et le telechargement [O/N] ? "
if not "%ERRORLEVEL%"=="1" exit /b 1
pwsh.exe -NoProfile -File "%~dp0Installer.ps1" -LicenceSdkAcceptee -Play
if errorlevel 1 (
  echo Echec de l'installation. Consulter le message ci-dessus et README.md.
  pause
  exit /b 1
)
echo Ouvrir ArenaLab-Emu.cmd pour choisir une application ou Vue-Play.cmd pour le profil Play.
pause
exit /b 0
