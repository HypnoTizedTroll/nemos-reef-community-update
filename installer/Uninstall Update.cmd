@echo off
rem Removes the Nemo's Reef Community Update and puts the original files back.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\nemo-update.ps1" uninstall
echo.
pause
