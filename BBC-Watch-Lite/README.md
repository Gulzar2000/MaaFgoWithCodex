# BBC-Watch Lite 0.1.5

面向 Windows x64、国服 FGO、MuMu 的独立桌面调度工具。由 FGOShift 演进，与 [BBC-Watch](https://github.com/Gulzar2000/MaaFgoWithCodex/tree/main/BBC-Watch) 分开运行。没有要求原项目采用这套结构。此包不改动原作者仓库。

## 运行与分享

把此目录与 MaaFgo 的 python、agent、resource 放在一起。先用 01_启动.bat，或在 Windows 上运行内嵌 Python 的 gui_app.py。使用方法在先读我.txt。02_离线自测.bat 不连接模拟器。实机调度需要已有的 BBC TCP 服务。

交流时直接发送这个源码 ZIP 即可。若要提 PR，先与维护者确认是否接受新增独立目录。在自己的 fork 创建分支，将 BBC-Watch-Lite 整个目录作为新目录添加到仓库根目录，保留原 BBC-Watch。用 GitHub 的 Compare & pull request 检查只新增此目录，建议先建草稿。无需上传 EXE、个人配置、CSV 排班、设备截图或日志。若此前提交过单独的一人队补丁，先讨论共享模块如何去重。源码包包含 Windows 窗口依赖 DLL，提交前与维护者确认二进制文件及素材的分发许可。

建议标题为「新增可选的羁绊排班桌面工具」。建议说明如下。

> 这个独立工具提供排班预览、按编队选择主力及助战策略、截图取样、开刷前检查与进度核对。依赖本机 MaaFgo 和带 TCP 服务的 BBC。请协助评估桌面交互与单主力配队逻辑。尚未完成 Windows + MuMu 端到端验收，满仓整理默认暂停。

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
