@echo off
rem Nemo's Reef Sharper Art Maker: makes sharper pictures for the Community Update on this PC, from your own game.
rem Nothing is downloaded or shared. It never changes the game folder or your saves.
setlocal
if not exist "%~dp0maker\python\python.exe" (
  echo.
  echo   STOPPED: the Maker folder is incomplete. Extract the whole zip first ^(right-click it, Extract All^).
  echo.
  pause
  goto :eof
)
"%~dp0maker\python\python.exe" -I -B "%~dp0maker\app\make_sharper_art.py" %*
echo.
pause
