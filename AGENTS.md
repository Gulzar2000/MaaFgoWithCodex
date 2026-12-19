# MaaFgoWithCodex 接手指南

项目只有一个 [BBC-Watch](BBC-Watch/桌面使用.md)。界面和命令行共用 scheduler.py 的段推进、控制互斥和 bbc_shared 基础模块。先分清任务类型。多策略从地图开始，通过 rotation.cmd schedule 复用 FGOShiftData；路线轮换从队伍确认页开始，通过 rotation.cmd chain 复用 plans 下的 history.jsonl。禁止跨类型盲目恢复。路线模式支持 TCP 与窗口控制，多策略使用本机 TCP。根目录运行 pwsh -File .\distribution\check.ps1 验证，见 [结构说明](distribution/README.md)。

本仓库在 MaaFgo 基础上增加了 Windows 简中服的 BBchannel 轮换和异常值守。处理轮换任务时从 [快速开始](BBC-Watch/快速开始.md)、[实测记录](BBC-Watch/交接文档.md) 和 [命令说明](BBC-Watch/命令行与换队.md) 入手。下列命令在仓库内的 `BBC-Watch` 目录执行。

## 先确认现场

- 编队列表来自 [fgo-bond-planner（FGO 羁绊规划器）](https://github.com/Gulzar2000/fgo-bond-planner) 的「导出 CSV」。先确认用户指定的 `羁绊轮换.csv` 版本，预检和执行使用同一份文件。遇到列名、从者 ID 或批次解析错误时，对照规划器 `app.js` 的导出逻辑和本仓库 `BBC-Watch/rotation.py` 的 `plan()`。不要用示例表替代用户计划开战。

- 先看 Git 状态。仓库根目录的 `agent/custom` 与 `assets/resource` 提供编队逻辑和素材。运行环境由本机安装脚本复制。核对正在控制的仓库、模拟器序列号和 BBC 实例，避免操作旧副本。
- 对代码审查和离线测试，使用下方命令。实机前按用户本次指示核对关卡、队伍、局数、补体与梦火额度。历史记录里的额度已经用完，不沿用。单独核对 BBC 自己的补体、自动关机和技能策略。
- 每次异常只读取本次需要的日志和截图。记录可复用经验时，写明复现条件、观察结果、处理方式和未验证边界。私人截图、策略、轮换表、设备配置、日志和运行环境留在本地。

## 离线回归

```powershell
.\rotation.cmd plan --csv .\data\example.csv
.\rotation.cmd check --csv .\data\example.csv
.\runtime\python\python.exe -X utf8 -m unittest -v
```

示例只用于导入和素材预检。Win32 弹窗测试需要可见桌面，原始 26 批回归样本不随仓库分发。检查跳过原因。单测通过不能替代实机验收。

## 查代码和排障

| 入口 | 职责 |
| --- | --- |
| `rotation.py`、`items.py` | CSV 校验、批次合并、消耗额度、串行执行和历史记录 |
| `bbc.py`、`observer.py` | BBC 窗口、次数回读、完成弹窗、ADB 前台与截图 |
| `route.py`、`refill.py` | 退出、原关重进、指定果实与数量复核、助战选择 |
| `maa_bridge.py`、`grand.py`、`dream_fire.py` | Maa 编队、茶壶、冠位礼装、跨批梦火 |
| `watch.py`、`incident.py`、`raid.py` | 独立异常监控和诊断。不要与 chain 同时控制桌面 |

检查 `plans/<摘要>/history.jsonl` 和 `.\bbc.cmd status`。遇到 pending 先查实际现场，不自动重跑、重复补体或重复喂梦火。只有日志末条与起始批 complete 一致、BBC 空闲且画面匹配战利品页时才考虑 `--resume-loot`，详见快速开始。原关消失或身份不明时保留现场，由用户决定下一个目标。不同活动需重新采图。

满仓只交给 [burn.py](BBC-Watch/burn.py) 在明确启用 `--sell-unlocked` 时处理。此开关会变还从者页所有可选卡，包括普通从者。不要让 AI 点击变还或自动改锁。详见 [使用说明](BBC-Watch/命令行与换队.md#满仓时本地变还)。

## 异常恢复

查看 BBC-Watch/桌面使用.md。每次异常通过 recovery_session.py 启动一个临时 Codex 任务，recovery_mcp.py 提供 game 工具。不要逐动作启动 CLI。多策略通过 schedule_recovery.py 隔离当前设备及调度器所有权。任务数不等于推理次数。核对运行前选择的权限，完全访问仅适用于明确启用的恢复任务。logs/经验 内记录只能作为参考。
