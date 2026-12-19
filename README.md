# BBC-Watch · FGO 羁绊轮换

在 [fgo-bond-planner](https://github.com/Gulzar2000/fgo-bond-planner) 里规划编队，导出 CSV，再选一个工具交给 BBchannel 执行。适用 Windows x64、简中服 FGO 和 MuMu。常规轮换无需 Codex。

| 入口 | 适用场景 | 连接方式 | 开始使用 |
| --- | --- | --- | --- |
| [BBC-Watch](BBC-Watch/快速开始.md) | 命令行分批执行、原关重进、可选 Codex 异常诊断 | BBC 本地 TCP（自动优先）或 3.95 窗口 | [安装和导入](BBC-Watch/快速开始.md#首次克隆) |
| [BBC-Watch Lite](BBC-Watch-Lite/README.md) | 桌面排班预览、截图取样、动态前排 | 带本机 TCP 接口的 BBC | [启动脚本](BBC-Watch-Lite/01_启动.bat) |

**同一设备一次只运行一个入口。** 两套工具分别记录进度，无法自动接续对方的剩余局数。Lite 尚未通过完整实机验收。先用自己的表做一段一局的有人值守测试，核对助战、茶壶、苹果和梦火设置。不要用示例开战。

> [!WARNING]
> **先锁定所有需要保留的卡牌。** 命令行版启用 [--sell-unlocked](BBC-Watch/命令行与换队.md#满仓时本地变还) 后会清空筛选，变还「从者」选项卡中所有未锁定且可选的卡牌，包括普通从者、芙芙和所有星级种火。**变还不可撤销。** Lite 有单独的实验性单张种火整理功能。两版初始默认都暂停，升级后请核对已有设置。

## 获取与安装

- 完整源码保留 MaaFgo 的目录结构。命令行版按快速开始准备本地运行环境，Lite 也能使用其内嵌 Python。
- 轮换工具包包含 `bbc_shared` 共享模块、两个入口和配套说明。解压到独立工作目录，将可信 MaaFgo 的 `agent` 和 `resource`（或 `assets/resource`）放在两个入口旁。命令行版仍需运行安装脚本，Lite 也可以直接放在含 `python` 的 MaaFgo 安装目录里。
- 取样应包含独有的关卡文字。活动关消失、列表重排或身份不明时停止并人工选择。

## 项目与来源

[项目结构与分发](distribution/README.md) · [Agent 指南](AGENTS.md) · [命令与换队](BBC-Watch/命令行与换队.md) · [实测记录](BBC-Watch/交接文档.md)

本仓库基于 [xlxyvergil/MaaFgo](https://github.com/xlxyvergil/MaaFgo)，沿用其编队实现与识图资源。完整源码另存有 README.MaaFgo.md。Lite 由 [Nekomimi-box](https://github.com/Nekomimi-box) 在 [PR #1](https://github.com/Gulzar2000/MaaFgoWithCodex/pull/1) 中贡献。

[仓库许可证](LICENSE) · [Lite 桌面组件说明](BBC-Watch-Lite/native/NOTICE.txt)
