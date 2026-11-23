# macOS 应用与后台服务

面向开发和排障。使用说明见 [README](../README.md)。

## 组成

```
AI 工具的 hooks ──▶ hook-spool/（事件队列） ──▶ 后台服务（Python） ──▶ task-trace.sqlite3
        │                                      ▲   127.0.0.1:62679
        └─ 读取任务卡、提交更新（直接读写数据库）     │
                                       macOS 应用（Swift，菜单栏 + 窗口）
```

- **macOS 应用**（`desktop/Sources/TaskTraceDesktop/`）：SwiftUI / AppKit 菜单栏应用，通过本机 HTTP 服务读取和修改记录。
- **后台服务**（`plugins/task-trace/companion.py`，随应用打包在 `Contents/Resources/companion/`）：处理事件、读取各工具的会话记录、提供界面用的接口。它本身不启动模型。
- **hooks**：各工具里写入的是一条 `/bin/sh` 命令，指向数据目录里的程序副本 `runtime/task-trace/collector.py`。所以移动或删除应用、源码都不会让它们失效。Python 或副本不在时，命令直接输出 `{}` 并以 0 退出，不会拦住工具。
- 任务卡的读取和 AI 提交的更新都直接读写数据库，**不依赖后台服务在运行**；服务停掉期间的事件留在 `hook-spool/`，下次启动时处理。

## 生命周期

- 应用启动时检查 `127.0.0.1:62679/api/health`：
  - 已有同一构建的 Task Trace 服务在运行，就复用它；
  - 端口上是旧构建的 Task Trace 服务（`BUILD` 编号不同），就换成新的；
  - 端口被别的程序占着，就显示错误，不会结束那个程序。
- 退出应用时，只关闭它自己启动的服务。
- 服务启动时把插件文件同步到 `runtime/task-trace/`，内容变化才复制。
- 菜单栏里的「采集服务未连接，点击重新连接」用于手动重启服务。
- 贴边自动隐藏（`EdgeDock.swift`，标题栏按钮或菜单栏「贴边自动隐藏」）：拖动结束时窗口离屏幕左、右或上边缘不到 12 点就吸附过去；鼠标离开 0.6 秒后缩进边缘，只留 4 点宽的细边，鼠标碰到那条边（在顶部时推到菜单栏即可）就滑出。和另一块屏幕相接的边不吸附；吸附期间窗口保持在最前；用快捷键或菜单栏唤出时会先滑出。

## 文件位置

| 位置 | 内容 |
| --- | --- |
| `~/Library/Application Support/TaskTrace/task-trace.sqlite3` | 任务、路径、决定、事件 |
| `…/settings.json` | 设置（语言、任务卡更新、范围等） |
| `…/hook-spool/` | 尚未处理的 hook 事件 |
| `…/hook-context/` | 每个会话上次发出的任务卡摘要，用来判断这次是否要重发 |
| `…/runtime/task-trace/` | hooks 实际运行的程序副本 |
| `…/backups/` | 升级改动数据库结构前的完整备份 |
| `~/Library/Logs/TaskTrace/desktop-backend.log` | 应用启动的后台服务日志 |
| `~/Applications/Task Trace Backups/` | `install-desktop.sh` 替换前保留的旧版应用 |

环境变量 `TASK_TRACE_DATA_DIR` 可以换数据目录。注意采集器和服务必须指向同一个目录，否则界面看不到另一处的记录。

## 构建、安装与打包

```sh
sh scripts/build-desktop.sh               # 构建到 .runtime/desktop/Task Trace.app（本机架构）
sh scripts/build-desktop.sh --universal   # Apple 芯片 + Intel
sh scripts/install-desktop.sh             # 构建并安装到 ~/Applications，旧版先备份
sh scripts/install-desktop.sh --skip-build
sh scripts/package-release.sh --url-base https://github.com/realjru/task-trace/releases/download/v<版本>
```

- 构建直接用 `swiftc` 编译 `desktop/Sources/TaskTraceDesktop/*.swift`，部署目标 macOS 14，不下载任何依赖。
- 默认使用命令行工具里的 SDK；编译器和 SDK 版本不匹配时，用 `TASK_TRACE_SDK=/path/to/MacOSX.sdk` 指定。
- 产物是 ad hoc 签名，没有公证。
- `install-desktop.sh` 不修改 hooks，也不改工具的信任状态。遇到同名的其他应用、符号链接或正在运行的目标应用时会停下，不会结束进程或覆盖文件。
- `package-release.sh` 生成通用二进制的 DMG、ZIP、Homebrew cask 和校验值，放在 `dist/`。推送 `v*` 标签时，GitHub Actions 会自动运行它并发布。
- 发布后运行 `sh scripts/publish-cask.sh <标签>`：从这个版本的 Release 取出 cask，核对它指向的是这个版本，再提交到 `realjru/homebrew-tap`。它用本机的 `gh` 登录，不在 GitHub 上存放任何令牌；重复运行不会产生新提交。

## 测试

```sh
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh     # Swift 客户端测试（本机没有 XCTest 时用断言适配器运行）
```

## 截图用的演示数据

`scripts/make-demo-data.py` 通过真实的事件和更新流程生成一份虚构任务，用来截 README 里的图，不会出现真实项目。

```sh
python3 scripts/make-demo-data.py /tmp/hhhh-demo/zh --lang zh
mkdir -p /tmp/hhhh-demo/home
HOME=/tmp/hhhh-demo/home TASK_TRACE_DATA_DIR=/tmp/hhhh-demo/zh \
  ".runtime/desktop/hhhh.app/Contents/MacOS/TaskTraceDesktop" -tasktrace.onboarded YES -tasktrace.language zh \
  -tasktrace.openTaskIDs '(<任务 id>)' -tasktrace.demoStages '("接入各家 AI 工具")' \
  -"NSWindow Frame TaskTraceTodoWindow" "200 150 420 790 0 0 1728 1117"
```

- 用一个空的 `HOME`，后台服务就不会导入本机真实的会话记录。
- 端口固定为 62679，所以要先退出正在用的 hhhh。
- `-tasktrace.openTaskIDs` 让指定的卡片启动时就展开（任务 id 在数据库的 `capture_threads` 表里）；`-tasktrace.demoStages` 让路径上这些名字的阶段保持展开，只用于截图。
- 窗口截图：`screencapture -x -o -l <窗口号> out.png`。README 用的四张图是 `docs/images/hhhh-zh.png`、`hhhh-en.png`（高 790）和 `hhhh-path-zh.png`、`hhhh-path-en.png`（高 890，展开一个阶段）。
- 演示实例会写入应用的偏好设置（窗口大小、语言等）。截图前用 `defaults export local.tasktrace.desktop` 备份，截完再 `defaults import` 恢复。

## 排障

- **界面显示「采集服务未连接」**：查看 `~/Library/Logs/TaskTrace/desktop-backend.log`，常见原因是缺少 Python（需要 3.9+，见 README）或端口被占用。
- **某个工具的会话没有出现**：看设置 →「AI 工具」里它的标签和「上次 trace」。各工具的停用、待批准检测见[接入说明](harnesses.md)。
- **任务卡没有更新**：确认「启用任务卡更新」已打开，且会话在「维护范围」内。AI 提交被拒绝时，原因会写在下一次的任务卡里，也记录在数据库的 `trace_checkpoints` 表中。
