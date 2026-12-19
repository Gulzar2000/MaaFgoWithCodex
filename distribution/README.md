# 目录与分发

| 目录 | 维护范围 |
| --- | --- |
| bbc_shared | 本机 TCP、ADB、CSV 字段、BBC 策略、国服界面签名及满仓模板 |
| BBC-Watch | 调度、排班、编队、值守及命令行。scheduler.py 负责推进，rotation.py 提供路线执行和命令入口 |
| BBC-Watch/gui | 桌面窗口、本机面板、报告、路线参数和任务启动 |
| distribution | 检查和导出 |
| agent、assets、bbcdll | MaaFgo 源码、图库和 TCP 补丁，工具包不复制这些目录 |

两种任务使用同一个 BBC-Watch 目录。运行边界和已有进度位置见 [桌面使用](../BBC-Watch/桌面使用.md)。

## 离线检查

从项目根目录运行 `pwsh -File .\distribution\check.ps1`。需要已安装的 BBC-Watch 运行环境、本机回环连接和可见 Windows 桌面。检查只使用命令行示例、测试窗口和 本机模拟服务，不开战。

## 导出独立工具包

执行 `pwsh -File .\distribution\export.ps1`。脚本通过 git archive 读取 HEAD 中的指定路径，输出到 BBC-Watch/debug。未提交的修改不会进入压缩包。发布前检查文件清单，保留 LICENSE、第三方说明及来源。包中含 GUI 的 webview.dll，不附带游戏、BBC、MaaFgo 主程序或私人运行环境。准备依赖见 [安装说明](../README.md#获取与安装)。

导出仅改变分发内容，不改变 GitHub 的 fork 关系。后续独立维护可以使用同一份目录清单，单独记录所验证的 MaaFgo 版本。
