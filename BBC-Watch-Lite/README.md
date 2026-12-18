# BBC-Watch Lite

由 [Nekomimi-box](https://github.com/Nekomimi-box) 贡献的 FGOShift 0.1.5 集成版。与 [命令行版](../BBC-Watch/快速开始.md) 共用 MaaFgo 素材，各自保存配置和进度。

## 首次运行

1. 将本目录放在 MaaFgo 主目录内，或使用本仓库已安装的 BBC-Watch 运行环境。双击 [01_启动.bat](01_启动.bat)，也可使用 [网页版](05_兼容网页版.bat)。源码包不附带独立 EXE。
2. 示例使用虚构 ID，只用于预览和演练。图库检查请使用规划器导出的完整 CSV。命令行版的精简 example.csv 不适用于 Lite。
3. 选择含 agent 的 MaaFgo 根目录，设置 BBC 主目录和已有的本机 TCP 接口。启动程序不会安装 TCP 补丁。按 [使用说明](先读我.txt) 取样并核对配队。首次联调保持满仓暂停，仅运行一段一局。完整实机流程尚未验收。

## 集成行为

- 自有从者的普通礼装填「其它五星」时，请手动装备并固定该从者位置。不会核对具体礼装名称，冠位额外槽仍按表处理。导出 Chaldea 草稿需改填明确的礼装。
- 结算截图仅用于交叉核对。缺少可靠的 BBC 完成数时停下对账。满仓整理一次只处理一张，仍满仓时需人工处理。
- 进度绑定进本截图。旧进度或重新取样后若提示不匹配，先人工核对剩余局数再归档。用户数据默认位于 %LOCALAPPDATA%\FGOShiftData。
- [02_离线自测.bat](02_离线自测.bat) 使用本机回环端口模拟 BBC，无需打开游戏。

## 来源和边界

参考 Gulzar2000/MaaFgoWithCodex 的 BBC-Watch 中 flex.py 的 SN 映射、技能约束、route.py 的路线复核思路及 burn.py 的双模板判据。overflow 下两张满仓模板来自其 burn_ui 目录。桌面端使用自己的 TCP 调度、进度记录和页面识别，没有打包原版命令行或批量变还逻辑。识别使用本机 MaaFgo 的目录、图库及适配的函数，仓库参考 [MaaFgo](https://github.com/xlxyvergil/MaaFgo)。外部组件说明见 native/NOTICE.txt。保留原来源署名，公开分发前请核对所有相关授权。此包不包含个人账号、游戏完整图库或 BBC 程序。

## 性能及验证

按边缘分块检查连续黑蓝边，遇到非边框行即停。额外用纯色色带与严格 16:9 匹配纠正蓝色游戏标题误裁。已解码模板按一次运行缓存。五位均未变更时复用同一对稳定帧，操作后重新抓图。不会跨操作缓存游戏画面。
测试用五张 1280×720 国服样图，分别缩放为 960×540、1280×720、1600×900，叠加无边框、左右、上下和四周边框两种颜色，共执行 120 次校验。纯截图测试不覆盖模拟器传输、实际翻页和 BBC 交互。五槽性能抽样使用同一张队伍图内裁出的五个 158×158 区域作为测试模板，不能代替实际头像匹配率验证。

## 构建

~~~bash
zig cc -target x86_64-windows-gnu -municode -Wl,--subsystem,windows -Os -s build_src/launcher.c -o launcher.exe -luser32
python build_src/bundle.py launcher.exe "BBC-Watch Lite.exe"
~~~

轻量 EXE 内置面板及 Python 源码，依赖 MaaFgo 的 Python。另提供可选的 PyInstaller 构建脚本。两种形式均需要外部图库。仅使用受信的本地 MaaFgo 安装。
