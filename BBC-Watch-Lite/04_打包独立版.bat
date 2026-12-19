@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo 仅供打包者使用，需要 Windows 64 位完整版 Python 3.12 与网络。
echo 只在当前文件夹新建独立打包环境，不向 Maa 内置 Python 安装软件。
where py.exe >nul 2>nul
if errorlevel 1 goto fail
if not exist ".buildpy\Scripts\python.exe" py -3.12 -m venv .buildpy
if errorlevel 1 goto fail
set "BUILDPY=.buildpy\Scripts\python.exe"
"%BUILDPY%" -m pip install -r requirements-build.txt
if errorlevel 1 goto fail
"%BUILDPY%" -m PyInstaller --noconfirm --clean --onefile --windowed --paths ".." --add-data "..\bbc_shared\assets;bbc_shared\assets" --add-data "ember_worker.py;." --add-binary "native\webview.dll;native" --add-data "native\NOTICE.txt;native" --name BBC-Watch-Lite-Portable --collect-all cv2 --add-data "panel.html;." --add-data "report.html;." --add-data "cn_signatures.json;." --add-data "samples\demo.csv;samples" gui_app.py
if errorlevel 1 goto fail
echo 完成。打开 dist 文件夹即可找到 BBC-Watch-Lite-Portable.exe。识图仍需选择外部 MaaFgo 安装目录。
pause
exit /b 0
:fail
echo 打包失败。请检查完整版 Python 3.12、磁盘空间和上面的网络提示。
pause
exit /b 1
