# BBC-Watch · FGO 羁绊轮换

在 [fgo-bond-planner](https://github.com/Gulzar2000/fgo-bond-planner) 规划编队，导出 CSV，交给 BBchannel 执行。适用 Windows x64、简中服 FGO 和 MuMu。常规轮换无需 Codex。

**[安装环境](BBC-Watch/快速开始.md#首次克隆) · [打开桌面版](BBC-Watch/01_启动.bat) · [桌面使用说明](BBC-Watch/桌面使用.md)**

原 Lite 面板已并入 BBC-Watch。打开同一个窗口，按当前游戏画面选择运行方式。脚本与桌面使用相同的调度代码和对应任务的进度。

| 需要做什么 | 面板 | 命令行 | 起始画面 |
| --- | --- | --- | --- |
| 为不同编队绑定策略、单主力、仅按礼装选助战、人工对账 | 多策略运行 | `rotation.cmd schedule` | 原关卡列表，需本机 TCP |
| 使用当前策略、固定前排、第三位同步、梦火和跨批补体预算、可选 Codex 恢复 | 路线轮换 | `rotation.cmd chain` | 队伍确认页，需已录制路线；明确续接时从战利品页开始 |

> [!WARNING]
> 两种任务默认遇满仓暂停。**启用路线轮换的「变还所有未锁定可选卡」或 [--sell-unlocked](BBC-Watch/命令行与换队.md#满仓时本地变还) 会清空筛选，变还从者页全部可选卡，包括普通从者、芙芙和所有星级的种火。请提前锁定所有需要保留的卡牌，变还不可撤销。** 多策略运行的单张种火整理单独授权。

同一设备一次只运行一个任务。请先检查 BBC 自身苹果、梦火和关机设置，用自己的表做一段一局的有人值守测试。关卡消失或身份不明时停下人工选择。合并后的完整实机流程尚未验收。

## 获取与安装

完整源码保留 MaaFgo 的目录结构。部署轮换工具包时保留同级的 `BBC-Watch` 和 `bbc_shared`，并提供兼容的 MaaFgo `agent` 和 `resource` 或 `assets/resource`。TCP 补丁只建议安装到项目副本，详见 [安装说明](BBC-Watch/桌面使用.md#给项目副本安装-tcp-补丁)。

## 项目与来源

[项目结构与分发](distribution/README.md) · [Agent 指南](AGENTS.md) · [命令与换队](BBC-Watch/命令行与换队.md) · [实测记录](BBC-Watch/交接文档.md)

本仓库基于 [xlxyvergil/MaaFgo](https://github.com/xlxyvergil/MaaFgo)，沿用其编队实现与识图资源。完整源码另存有 README.MaaFgo.md。原 Lite 界面由 [Nekomimi-box](https://github.com/Nekomimi-box) 在 [PR #1](https://github.com/Gulzar2000/MaaFgoWithCodex/pull/1) 中贡献。

[仓库许可证](LICENSE) · [桌面组件说明](BBC-Watch/gui/native/NOTICE.txt)
