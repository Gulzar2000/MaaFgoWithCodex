@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
call "%~dp0_python.cmd"
if not errorlevel 1 goto launch
where py.exe >nul 2>nul
if not errorlevel 1 goto installed
echo 没有找到 Python。请把 BBC-Watch 文件夹直接放入 MaaFgo 主目录。
pause
exit /b 1
:installed
py -3 -B -X utf8 "%~dp0gui_app.py" --browser
goto after
:launch
"%PY%" -B -X utf8 "%~dp0gui_app.py" --browser
:after
if errorlevel 1 pause
