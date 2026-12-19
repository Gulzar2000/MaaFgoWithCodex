# BBC-Watch Lite

由 [Nekomimi-box](https://github.com/Nekomimi-box) 贡献的 FGOShift 0.1.5 集成版。与 [命令行版](../BBC-Watch/快速开始.md) 共用 MaaFgo 素材，各自保存配置和进度。

## 首次运行

1. 将本目录放在 MaaFgo 主目录内，或使用本仓库已安装的 BBC-Watch 运行环境。双击 [01_启动.bat](01_启动.bat)，也可使用 [网页版](05_兼容网页版.bat)。源码包不附带独立 EXE。
2. 示例使用虚构 ID，只用于预览和演练。图库检查请使用规划器导出的完整 CSV。命令行版的精简 example.csv 不适用于 Lite。
3. 选择含 agent 的 MaaFgo 根目录，设置 BBC 主目录和已有的本机 TCP 接口。启动程序不会安装 TCP 补丁。按 [使用说明](先读我.txt) 取样并核对配队。首次联调保持满仓暂停，仅运行一段一局。完整实机流程尚未验收。

## 给项目副本安装 TCP 补丁

完整仓库的 [bbcdll](https://github.com/Gulzar2000/MaaFgoWithCodex/tree/main/bbcdll) 已包含 BBC 3.95.20261122 x64 的设备序列号和刷本次数回读修复。单独工具包不含补丁。仅在已准备好运行环境、项目副本已退出时，从完整仓库根目录用 PowerShell 7 执行。以下命令只适用于首次安装，保留日常版原样。

~~~powershell
$dest = '.\BBC-Watch\runtime\BBchannel\dist\BBchannel64'
$original = Join-Path $dest '_ctypes.pyd'
if ((Get-FileHash $original -ErrorAction Stop).Hash -ne (Get-FileHash .\bbcdll\_ctypes_orig.pyd -ErrorAction Stop).Hash) {
    throw '原始文件不匹配或已打补丁，停止安装。'
}
Copy-Item .\bbcdll\_ctypes_orig.pyd, .\bbcdll\bbc_tcp_server.py -Destination $dest -ErrorAction Stop
Copy-Item .\bbcdll\_ctypes.pyd -Destination $dest -ErrorAction Stop
~~~

在 Lite 中指定项目副本的 BBchannel 目录，启动副本后检查本机 127.0.0.1:25001。补丁会自动关闭部分通知，可能影响手动操作及依赖弹窗的命令行监控。不要同时启动两份 BBC。需要撤销时退出副本，用同目录的 _ctypes_orig.pyd 覆盖 _ctypes.pyd。已实测 Lite 连接、设备核验与设置读取，TCP 开战仍待验证。

## 集成行为

- 自有从者的普通礼装填「其它五星」时，请手动装备并固定该从者位置。不会核对具体礼装名称，冠位额外槽仍按表处理。导出 Chaldea 草稿需改填明确的礼装。
- 结算截图仅用于交叉核对。缺少可靠的 BBC 完成数时停下对账。满仓整理一次只处理一张，仍满仓时需人工处理。
- 进度绑定进本截图。旧进度或重新取样后若提示不匹配，先人工核对剩余局数再归档。用户数据默认位于 %LOCALAPPDATA%\FGOShiftData。
- [02_离线自测.bat](02_离线自测.bat) 使用本机回环端口模拟 BBC，无需打开游戏。

## 剑冠 VII 实测与取样

在「模拟器与取样」中，先在地图上取关卡名和难度，再手动打开 AP 弹窗，选择「冠位战 AP 确认」并点右侧「任务开始」文字取样。程序在两帧中核对标题、消耗和按钮，匹配才继续。切换关卡需重新取样。BBC 若停在战利品页，可选择「战利品页标题」并点左上角「获得的战利品」，退出时还会核对右下角「下一步」。不使用这些取样时遇到对应页面会暂停。

2026-12-18 国服 MuMu 2560×1440、BBC 3.95.20261122，当前队伍分两次各打 1 局。冠位助战的「助战编入确认」会打开详情，改为定位按钮后点击同一行头像。实机分段验证了进本、助战、第二位助战标记、茶壶关闭识别、战利品退出和回到原地图。切页纯色帧的退避仅离线回归。开战由命令行版控制 BBC 窗口，未验证 TCP 调度、自动换队和无人值守全流程。私人取样不随仓库分发。

## 来源和边界

与 `BBC-Watch` 共用的路径查找、原子写入、本机 ADB 校验、CSV 解析、BBC 策略校验/单页同步（含一人队与被动第三位）、视口裁边/纯色帧检测（`viewport.py`）、国服 UI 数值签名（`cn_profile.py` 与 `cn_signatures.json`）以及两张满仓双模板已统一收归 `../bbc_shared/`（独立 EXE 与 PyInstaller 打包脚本会一并内嵌所需模块与模板）。桌面端仍使用自己的 TCP 调度、进度记录和页面识别，没有打包原版命令行或批量变还逻辑。识别使用本机 MaaFgo 的目录、图库及适配的函数，仓库参考 [MaaFgo](https://github.com/xlxyvergil/MaaFgo)。外部组件说明见 native/NOTICE.txt。保留原来源署名，公开分发前请核对所有相关授权。此包不包含个人账号、游戏完整图库或 BBC 程序。

## 性能及验证

按边缘分块检查连续黑蓝边，遇到非边框行即停。额外用纯色色带与严格 16:9 匹配纠正蓝色游戏标题误裁。已解码模板按一次运行缓存。五位均未变更时复用同一对稳定帧，操作后重新抓图。不会跨操作缓存游戏画面。
测试用五张 1280×720 国服样图，分别缩放为 960×540、1280×720、1600×900，叠加无边框、左右、上下和四周边框两种颜色，共执行 120 次校验。纯截图测试不覆盖模拟器传输、实际翻页和 BBC 交互。五槽性能抽样使用同一张队伍图内裁出的五个 158×158 区域作为测试模板，不能代替实际头像匹配率验证。

## 构建

~~~bash
zig cc -target x86_64-windows-gnu -municode -Wl,--subsystem,windows -Os -s build_src/launcher.c -o launcher.exe -luser32
python build_src/bundle.py launcher.exe "BBC-Watch Lite.exe"
~~~

轻量 EXE 内置面板及 Python 源码，依赖 MaaFgo 的 Python。另提供可选的 PyInstaller 构建脚本。两种形式均需要外部图库。仅使用受信的本地 MaaFgo 安装。
