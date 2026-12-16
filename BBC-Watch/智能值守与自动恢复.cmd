@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PY=%~dp0runtime\python\python.exe"
if not exist "%PY%" (
  echo Codex Python runtime missing.
  pause
  exit /b 2
)
"%PY%" -X utf8 watch.py --recover --image %*
set "RC=%errorlevel%"
pause
exit /b %RC%
