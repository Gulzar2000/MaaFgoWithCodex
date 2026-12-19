@echo off
setlocal
chcp 65001 >nul
call "%~dp0_python.cmd"
if errorlevel 1 exit /b %errorlevel%
"%PY%" -X utf8 "%~dp0rotation.py" %*
exit /b %errorlevel%
