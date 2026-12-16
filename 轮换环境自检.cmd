@echo off
cd /d "%~dp0BBC-Watch"
call rotation.cmd plan
if errorlevel 1 goto done
call rotation.cmd check
if errorlevel 1 goto done
call bbc.cmd status
:done
pause
