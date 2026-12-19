@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
call "%~dp0_python.cmd"
if errorlevel 1 (
  pause
  exit /b 2
)
"%PY%" -X utf8 watch.py --recover --image %*
set "RC=%errorlevel%"
pause
exit /b %RC%
