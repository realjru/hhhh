# Task Trace 0.7.0 桌面使用说明

Task Trace 是原生 SwiftUI / AppKit 菜单栏应用，使用浮动窗口呈现任务脉络。它通过本机 HTTP 服务（`127.0.0.1:62679`）读取和更新记录，不需要浏览器或 MCP 面板。

默认窗口为 390 × 520 的单列任务清单。顶部依次是：

- 搜索（⌘F）；
- 窗口置顶图钉；
- 筛选菜单：按项目、按工具，以及“显示已隐藏的会话”；
- 设置。

清单依次为“已固定”“进行中”，以及按最近活动划分的“今天 / 昨天 / 近 7 天 / 更早”，各组可折叠。每行包含：

- 短任务名。暂定名以斜体灰字显示，悬停可看到当前进展与下一步；
- 实时状态点；
- 新进展圆点；
- 工具标记：只在出现多种工具时显示，如 CX = Codex、CC = Claude Code、GH = GitHub Copilot；
- 时间。

点击任务展开详情，从上到下是：

1. 状态行：运行状态 · 项目 · 工具 · 时间，以及名称的来源（AI 名、原会话标题、手动命名或暂定名）。
2. 提示：主题变化时的改名建议；你手改过的字段如果 AI 想更新，会显示“AI 想更新…”，可以采用或保留你的版本。
3. 目标、当前进展、下一步。没有 AI 归纳时，Claude Code 会话显示宿主自己的会话回顾。
4. 工作项：按进行中 / 受阻（写明卡在哪）/ 待做排列，已完成与已放弃的项折叠。右键可手动更正状态，之后 AI 不会改动这一项。
5. 便签：只有你能修改，AI 不会改动。
6. 路径：决定、里程碑、转向、问题与进展按时间排列，决定紧跟在做出它的那一轮后面。不同颜色的点见图例，蓝色空心圈表示尚未归纳的新进展。已被替代的决定会划掉，并标出改成了什么。点开一轮可以看到当时的原文，并可：
   - 打开原会话：Codex 用 `codex://threads/<id>` 打开 Codex Desktop；Claude Code 在终端运行 `claude --resume`；
   - 复制恢复命令；
   - 标为已读、固定、改写。

自动化、子代理、临时目录和空会话默认隐藏，列表底部可以显示，任务菜单中可以改为显示，不会删除数据。

## 构建与安装

环境要求：macOS 14+、Swift 编译器和匹配的 macOS SDK、Python 3.9+。默认由正在工作的 harness AI 归纳；可选的“后台 Codex”模式需要已登录的 Codex CLI。应用和后端均不依赖额外下载的框架或 Python 包。

```sh
sh scripts/install-desktop.sh
```

安装脚本先构建，再将应用复制到 `~/Applications/Task Trace.app`。若目的位置存在同 bundle ID 的旧版本，脚本会保留在 `~/Applications/Task Trace Backups/`；遇到其他应用、符号链接或正在运行的目标应用时会停止，不会结束进程或覆盖身份不明的文件。

也可以分开执行：

```sh
sh scripts/build-desktop.sh
sh scripts/install-desktop.sh --skip-build
```

构建直接使用 `swiftc` 编译 `desktop/Sources/TaskTraceDesktop/*.swift`，默认使用本机架构和 macOS 14 部署目标。`desktop/Package.swift` 保留标准 Swift Package 工程结构。脚本优先选择 Command Line Tools 的 `MacOSX.sdk`，可通过 `TASK_TRACE_SDK` 指定与本机编译器匹配的 SDK，例如：

```sh
TASK_TRACE_SDK=/path/to/MacOSX.sdk sh scripts/build-desktop.sh
```

脚本不升级或修改系统工具链。产物使用 ad hoc 临时签名，供本机运行；它不是已经公证的分发安装包。

## 打开与日常使用

从 Finder 打开 `~/Applications/Task Trace.app`，或手动运行：

```sh
open "$HOME/Applications/Task Trace.app"
```

应用驻留菜单栏，通过菜单入口或 **Control–Option–T** 显示或隐藏窗口；可在菜单中切换窗口置顶。关闭窗口后可再次从菜单栏打开；彻底退出使用“退出任务脉络”。如果快捷键被其他应用占用，菜单栏仍可使用。

任务列表、来源与个人便签保存在本机。已读是 Task Trace 自己的状态，只有明确标记的来源变为已读；来源实际内容变化后恢复未读。重复投递和节点合并保留已有状态。来源面板用于核对保存的原文，不保证定位到 Codex 中的具体消息。

## Codex 采集接入

桌面安装脚本不修改 hooks、信任或 Codex daemon。已经配置并信任过 Task Trace 用户 hooks 的环境可以继续使用，不需要因安装桌面版本而重新审核。

新环境先运行 `sh scripts/install-local.sh`，再在 Codex CLI 的 `/hooks` 中审核“Task Trace: 保存本地事件”。定义位于 `~/.codex/hooks.json`（可由 `CODEX_HOME` 改变），采集命令仍指向此仓库中的 `plugins/task-trace/collector.py`。因此当前安装仍需保留仓库和原 Python 路径；移动仓库后应重新安装采集定义并审核变更，而不是修改信任记录。

默认采集已接入 harness 的全部本地项目、启用 AI，可在组件设置中调整范围和开关。hooks 保存事件并在宿主支持的上下文入口提醒当前 AI：在实质进展后、最终回复前执行本地 prepare/submit，归纳当前会话的证据。桌面服务本身不另开模型；“请求会话更新”会等下一轮会话处理。宿主未提供工具权限、忽略提示或暂未继续时，原始记录仍保留，AI 归纳可能尚未更新。一轮结束不等于任务已完成。应用不会自动遍历或导入过去的聊天。

AI 使用当前 harness 的模型与额度，任务概要和证据通过该会话提供给模型；切换后台 Codex 后才由独立 Codex 进程处理。关闭 AI 不会停止原始事件的本地采集；要暂停采集，需要关闭采集开关或在 `/hooks` 禁用相应定义。

名称可以选“AI 简短名称”或“原会话标题”。原会话模式仅改变展示，不覆盖已归纳的名称；人工改名优先。未提供真实标题的宿主沿用已保存名称，不拿首条长输入充当会话标题。Codex 只读取已经采集过的会话标题，每分钟刷新一次。

## 后端、数据与打包结构

应用使用 `http://127.0.0.1:62679` 的本地服务，先核对健康接口中的服务身份与版本，再复用或启动实例。桌面与后端版本均为 0.7.0。应用不会为了占用该端口而结束其他进程。

| 位置 | 用途 |
| --- | --- |
| `.runtime/desktop/Task Trace.app` | 构建产物 |
| `~/Applications/Task Trace.app` | 安装后的应用 |
| `Contents/MacOS/TaskTraceDesktop` | 原生可执行文件 |
| `Contents/Resources/companion/companion.py` | 随应用打包的本地服务入口 |
| `~/Library/Application Support/TaskTrace/task-trace.sqlite3` | 任务、来源、事件与归纳状态 |
| `~/Library/Application Support/TaskTrace/hook-spool/` | 等待处理的事件 |
| `~/Library/Application Support/TaskTrace/settings.json` | 采集范围和 AI 开关 |
| `~/Library/Logs/TaskTrace/desktop-backend.log` | 应用启动的后端日志 |

应用包只包含必需的 Python 运行文件及配套资源，不包含测试、缓存、用户数据或整个仓库。`Info.plist` 的 `TaskTraceSourceRoot` 保存构建时的仓库位置，用于连接既有采集配置。应用会为后台进程提供该位置，以及能找到本机 Codex 的环境。

退出应用时，它会关闭自己启动的后端，复用的外部实例仍会继续运行。若此前通过 `scripts/start-companion.sh` 启动过服务，可继续复用；这类服务的日志和进程记录在仓库 `.runtime/` 中，需要时使用 `scripts/stop-companion.sh` 管理。停止本地服务不等于禁用 hooks：事件仍可进入队列，在服务再次启动后处理。

普通使用建议保留默认数据目录。使用 `TASK_TRACE_DATA_DIR` 时，采集器与服务必须指向同一目录，否则应用不会看到另一处保存的记录。

## 检查与排障

本机验收（2026-10-19）：原生应用已安装至 `~/Applications/Task Trace.app`。已实际验证包内后端自动启动、退出时关闭自建后端、重开后恢复选中任务与便签、主题人工修改、刷新保留编辑草稿、节点来源展开与逐条已读、固定节点、紧凑窗口，以及原生界面发起 AI 归纳后保留人工主题和便签。原有 10 条用户 hooks 仍为 `trusted`。

自动验证为 100 项 Python 测试，以及 8 项 Swift 客户端测试方法。本机 SwiftPM 与 XCTest 工具链不可用，Swift 方法通过显式 SDK 和临时断言适配器运行；标准 XCTest 测试源码保留在 `desktop/Tests/TaskTraceDesktopTests/`。

0.4.0 验收（2026-10-24）：已重新构建并安装原生应用，验证默认折叠清单、展开后的无标题详情、彩色 trace、任务置顶及重启持久化、取消置顶、来源筛选。原有任务和便签保留，包内后端自动启动，原有 10 条 Codex hooks 仍为 `trusted` 并持续接收本机事件。最新验证为 152 项 Python 测试、11 项 OpenCode 适配测试和 10 项 Swift 客户端测试方法。其他 harness 已通过格式与配置测试，尚未逐一进行宿主实机验收；接入命令见[多工具配置说明](harnesses.md)。

0.5.0 验收（2026-10-24）：已构建、安装并打开 `~/Applications/Task Trace.app`，健康接口确认为 0.5.0。实际验证了窗口置顶及重启保留、固定任务移到顶部并自动展开、取消固定后收起、各组独立折叠、未固定任务只显示标题，以及 AI 名称和原会话标题切换（当前会话显示 GPT-todo）。人工标题和全部便签保留。实际会话的 prepare/submit 已将名称改为 Task Trace，保存 4 条决定与 4 条已完成事项，重复进展合并后 4 个节点仍保留 5 条未读来源；决定可展开引用和原文。兼容修复清除了过时改名建议、允许缩短旧自动里程碑，并把旧后台任务状态转为等待会话归纳，保留历史错误记录。

最终验证为 198 项 Python 测试（126 项插件、69 项集成及 3 项评测框架自检）、12 项 OpenCode 适配测试、13 项 Swift 客户端方法。真实 Codex 会话完成 hook 提醒 → 当前 AI prepare/submit → Stop 的端到端验证，8 项检查通过。独立归纳评测最终 96/100、14 个检查点零硬性失败，见[评测报告](trace-evaluation.md)。安装前数据库已备份，现有 12 个任务、全部便签及来源 ID 保留。

其他 harness 尚未逐一进行宿主实机验收。当前 Codex hooks 持续采集；应用内的 hooks 配置检查曾因 app-server initialize 超时显示“状态待确认”，这与采集事件是否已收到分别显示，不代表自动获得新的信任。构建、安装与归纳均未改写 hooks 信任记录。

界面验收截图位于 `.runtime/evidence/task-trace-0.5-list.png` 与 `task-trace-0.5-detail.png`；当前会话检查点保存结果位于 `.runtime/evidence/current-checkpoint-saved.json`。

```sh
python3 plugins/task-trace/codex_bridge.py --check-hooks
```

此命令只读取配置和信任状态。`trusted` 表示定义已审核；仍需确认采集开关、项目范围，以及会话是否加载 hooks。`untrusted` 或 `modified` 应在 `/hooks` 审核当前定义；`absent` 应核对配置目录和仓库路径。

没有新记录时，先检查采集状态与数据目录。AI 失败时，检查 Codex 登录和额度，再使用界面重试。端口被其他服务占用时，应识别对应程序后自行处理；安装脚本和应用不会强制终止占用者。

后端更改后应重新构建安装。若复用了此前独立启动的旧服务，先用原启动方式停止旧服务，再重新打开应用，才能使用新打包的后端。

0.6.0 验收（2026-10-25）：基于真实数据诊断，原 119 个任务中 107 个停留在“待归纳任务 · 原始提示”，其中 86 个是 Codex 自动生成的建议请求；数据库因未截断的工具输出达 486 MB（单条 17 MB），超出归纳上下文上限。0.6.0 安装后首次启动自动备份原库，压缩为 51 MB，积压的 260 条事件全部处理、无失败；136 个会话中 20 个真实任务可见，116 个自动/脚本/空会话默认隐藏。所有任务都有可读标题与一句话进展。新的归纳契约在真实数据副本上用后台 Codex 复核 3 个问题任务：话题漂移的会话改名为“VPN 测速与配置”，过时状态更新为“首版已可本地试玩并打包…仍需好友联机、微信真机验收与发布”，冗长摘要压缩为一句。10 条 Codex hooks 仍为 `trusted`。自动验证为 136 项插件测试、71 项集成测试、3 项评测框架自检及 13 项 Swift 客户端方法；界面截图见 `.runtime/evidence/task-trace-0.6-live.png`。

## 备份与移除

备份时先暂停采集，退出应用并停止仍由旧脚本运行的服务，再复制整个 `~/Library/Application Support/TaskTrace` 目录。不要在数据库写入期间只复制主数据库文件而遗漏 WAL。

仅删除应用不会删除数据，也不会停用用户 hooks。完整移除时先在 `/hooks` 禁用 Task Trace，再从 `~/.codex/hooks.json` 移除对应采集命令并保留其他定义；退出应用，停止仍运行的旧独立服务，然后删除 `~/Applications/Task Trace.app`。如不再需要兼容插件，可按[后端说明](companion.md#备份与移除)移除插件。任务数据是否保留由用户自行决定。
