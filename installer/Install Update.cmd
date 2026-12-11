@echo off
rem Installs the Nemo's Reef Community Update. Backs up your reef first.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\nemo-update.ps1" install
echo.
pause
