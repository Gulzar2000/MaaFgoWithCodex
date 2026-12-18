# 目录与分发

| 目录 | 维护范围 |
| --- | --- |
| BBC-Watch | 命令行、Win32、轮换、值守、实测记录和独立测试 |
| BBC-Watch-Lite | 桌面面板、TCP 客户端、调度、取样和独立测试 |
| distribution | 双入口离线检查与工具包导出 |
| agent、assets、bbcdll 等 | 完整源码中的 MaaFgo 实现、图库和 BBC 适配。沿用上游路径，工具包不复制这些目录 |

两个入口共用规划器导出格式和 MaaFgo 数据。它们对示例、助战、进度、卖卡的处理不同。改动时分别测试，不共享可写进度。完整源码保留原始 Git 历史和根目录的 README.MaaFgo.md，方便继续对照上游。

## 离线检查

从项目根目录运行 `pwsh -File .\distribution\check.ps1`。需要已安装的 BBC-Watch 运行环境、本机回环连接和可见 Windows 桌面。检查只使用命令行示例、测试窗口和 Lite 模拟服务，不开战。

## 导出独立工具包

执行 `pwsh -File .\distribution\export.ps1`。脚本通过 git archive 读取 HEAD 中的指定路径，输出到 BBC-Watch/debug。未提交的修改不会进入压缩包。发布前检查文件清单，保留 LICENSE、第三方说明及来源。包中含 Lite 的 webview.dll，不附带游戏、BBC、MaaFgo 主程序或私人运行环境。准备依赖见 [安装说明](../README.md#获取与安装)。

导出仅改变分发内容，不改变 GitHub 的 fork 关系。后续独立维护可以使用同一份目录清单，单独记录所验证的 MaaFgo 版本。
