@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "FGO_PY="
if exist "..\BBC-Watch\runtime\python\python.exe" set "FGO_PY=..\BBC-Watch\runtime\python\python.exe"
if exist "..\python\python.exe" set "FGO_PY=..\python\python.exe"
if exist "python\python.exe" set "FGO_PY=python\python.exe"
if defined FGO_PY goto launch
where py.exe >nul 2>nul
if not errorlevel 1 goto installed
echo 没有找到 Python。请把 BBC-Watch-Lite 文件夹直接放入 MaaFgo 主目录。
pause
exit /b 1
:installed
py -3 -B -X utf8 "%~dp0gui_app.py" --browser
goto after
:launch
"%FGO_PY%" -B -X utf8 "%~dp0gui_app.py" --browser
:after
if errorlevel 1 pause
