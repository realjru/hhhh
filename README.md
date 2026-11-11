# Task Trace · 任务脉络

中文 | [English](README.en.md)

**同时开着好几个 AI 编程任务？切回任何一个，几秒钟就能想起它在干什么。**

Task Trace 是一个 macOS 菜单栏应用（macOS 14 及以上）。它把本机各个 AI 工具的会话放进一个列表，并为每个会话维护一张任务卡。卡片由正在那个会话里干活的 AI 顺手更新；Task Trace 自己不启动模型、不联网，数据只存在本机。

## 为什么做这个

让 AI 写代码以后，人常常同时推进好几件事：一个会话在修 bug，一个在重构另一个项目，还有一个在整理文档。AI 干活时你去看别的，等切回来，得先把这个任务的上下文重新拼起来：

- 当初要做什么？
- 做到哪一步了，验证过没有？
- 之前定过什么，后来又改了什么？
- 它现在是在等我，还是还在跑？

答案都埋在长长的聊天记录里，每切换一次就要翻一遍。同时跑的任务越多，花在「回忆」上的时间就越多。

Task Trace 把这几个问题的答案放在每个会话的一张卡片上。切回一个任务时，读这张卡片就够了。

## 切回一个任务时

<p align="center"><img src="docs/images/task-trace-zh.png" width="400" alt="Task Trace 窗口：展开的任务显示目标、现状、下一步和路径，下方按工具分组列出其他同时进行的任务及各自的状态"></p>

<p align="center"><sub>演示数据：同时进行的 6 个任务。展开的那个在等你决定；其余的有的在等授权、有新回复，有的还在运行。</sub></p>

**先看哪个需要你。** 所有 AI 工具（Codex、Claude Code、Gemini CLI 等 16 个）的会话都在一个列表里，固定的任务置顶，其余按工具分组，可以搜索和筛选。每个任务只显示一个最要紧的状态：待授权、待回答、等你决定、出错、新回复、进行中……有新进展的标「N 新」，展开卡片即算已读。

**再展开卡片。** 卡片上每一部分回答一个问题：

| 你想知道 | 看卡片上的 |
| --- | --- |
| 这是干什么的？ | **目标** |
| 做到哪了？ | **现状**：整个任务到了哪一步，而不是最后一轮做了什么 |
| 接下来做什么？在等谁？ | **下一步**；在等你时，列表上显示「等你决定」 |
| 之前定过什么？ | **决定**：仍然有效的那些。改了主意的划掉并标出「→ 改为」；同一主题的几条合并成一条，标「合并自 N 条」 |
| 是怎么走到这里的？ | **路径**：里程碑、转向、出过的问题按时间排开；较早的点和已完成的阶段折叠起来 |
| 这里怎么测试、用什么工具？ | **约定**：收在路径右上角的「约定 N」里 |

路径上的圆点：橙色是决定，绿色是里程碑，紫色是转向，红色是问题或返工，灰色是普通进展，蓝色空心圈是还没归纳的新进展。

**需要细节时再往下看。** 点开路径上的一个点，能看到那一轮你和 AI 的原话。也可以直接回到原会话：Codex 在 Codex Desktop 打开，或复制 `codex resume` 命令；Claude Code 在终端恢复。各工具都只能跳到会话，不能跳到某一条消息。

此外，每张卡片有一块只有你能写的**便签**。脚本运行（`codex exec`、`claude -p`）、子代理、临时目录里的会话和空会话默认隐藏（不删除），列表里只留真正的任务。

## 卡片是谁写的

最清楚这一轮做了什么的，是正在那个会话里干活的 AI。所以由它来更新卡片，不另起模型重读聊天记录：

1. 你在设置里为某个 AI 工具打开 hooks 后，它会在会话开始、收到你的消息、调用工具、完成回复时通知 Task Trace。
2. 你每次发消息，hooks 把这个会话的任务卡和更新规则作为附加上下文交给 AI。
3. AI 在回复前运行一条命令，提交这一轮的变化。
4. 代码检查这次更新，不合规则就退回并说明原因，AI 改好后重交。例如：
   - 只有你采纳、已实施或已验证的选择才算决定，讨论中的方案不算；
   - 改主意要引用并替代旧决定，旧决定保留；
   - 决定多了要按主题合并，合并后的决定限一行；
   - 你锁定的内容 AI 改不了。

**你说了算。** 卡片上的名称、目标、现状、下一步、路径点和决定都能双击修改。改过的内容自动锁定，AI 不再改写；鼠标移上去会出现锁形开关，可以随时解锁，交还给 AI。

需要知道的几件事：

- **任务卡会发给 AI 工具所用的模型**，它和你的对话一起作为提示词的一部分发出。Task Trace 本身不向任何地方发送数据。
- **会多用一些 token**：每次发消息附带任务卡，一般两三百 token，内容很多的任务约 1.5 千 token；新会话的第一轮和之后每 25 轮还会附带一次完整规则，约 1 千多 token。AI 每轮还要多运行一次更新命令。如果只想让重要任务有卡片，可以在设置里把「维护范围」改成只维护固定的任务。
- **AI 工具会不会每轮都请求批准这条命令**：Claude Code、OpenCode 会自动放行；为 Kilo Code 打开 hooks 时，会在它的配置里加一条只放行这条命令的规则；其他工具按它们自己的权限设置，可能会询问。
- **hooks 出问题时直接放行**：Python 缺失、Task Trace 已卸载、服务没在运行时，hooks 都直接放行，不会拦住你的 AI 工具。

更详细的规则见[归纳契约](docs/summary-contract.md)和[完整提示词](plugins/task-trace/prompts/trace-summary.md)；真实多轮评测见[评测记录](docs/trace-evaluation.md)。

## 支持的 AI 工具

下表只列出 hooks 能把任务卡交给 AI 的工具；在设置 →「AI 工具」里每个工具一个开关。

| 工具 | 验证程度 | 说明 |
| --- | --- | --- |
| Codex（CLI / Desktop） | 实测：hooks 采集、多轮真实模型更新 | 也读取历史会话；打开后要在 Codex 里运行一次 `/hooks` 信任 |
| Claude Code | 实测：日常使用 | 也读取历史会话；更新命令自动放行 |
| Qwen Code、OpenCode、Kilo Code | 在 Linux 容器里用真实模型跑通完整一轮 | |
| Gemini CLI | 历史会话读取实测；hooks 只做了格式测试 | 也读取历史会话 |
| Cline | 采集实测 | CLI 版的 hooks 输出不会进入模型，AI 维护不了卡片；VS Code 插件版按源码支持，未实测 |
| Factory Droid、CodeBuddy Code | hooks 触发实测；完整一轮需要登录，未测 | |
| Cursor、GitHub Copilot CLI、Devin、Kiro、Trae、JetBrains Junie、Amp | 按文档实现，只验证了安装与移除 | Trae 需要在它的设置里打开 Hooks；Copilot CLI 只在会话开始时收到卡片 |

- **没装 hooks 的会话**：Codex、Claude Code、Gemini CLI 的历史会话即使没装 hooks 也会列出来（只读读取它们的会话记录），但没有 AI 维护卡片，路径只显示最近 3 轮。
- **列表里没有的工具**：只要它有 hooks，就可以在「添加其他工具…」里接入。那里有现成的采集命令，也可以复制一段说明给那个工具的 AI，让它自己完成配置。
- **不支持的工具**：Aider、Zed 没有 hooks；Windsurf、Augment、Crush、Goose、iFlow CLI 的 hooks 输出进不了 AI 的上下文。

各工具的配置文件位置、检测逻辑和实测细节见[接入说明](docs/harnesses.md)。

## 安装

后台服务和 hooks 需要 **Python 3.9 或更新版本**。macOS 自带的 `/usr/bin/python3` 要先装 Apple 命令行工具才能用（终端运行 `xcode-select --install`），也可以用 Homebrew 安装 Python。缺少 Python 时应用会提示你，hooks 会直接放行，不影响 AI 工具。

### 方式一：下载应用（推荐）

1. 从 [Releases](https://github.com/realjru/task-trace/releases/latest) 下载 `Task-Trace-<版本>.dmg`，打开后把 Task Trace 拖进「应用程序」。
2. 第一次打开时，如果 macOS 提示无法验证开发者：
   - **macOS 15 及以后**：先双击打开一次，出现拦截提示后点「完成」；然后打开「系统设置 → 隐私与安全性」，在页面下方找到 Task Trace，点「仍要打开」并输入密码。这个按钮只在尝试打开后的一小时内出现。
   - **macOS 14**：在「应用程序」里右键 Task Trace →「打开」→「打开」。
   - 也可以在终端运行：`xattr -dr com.apple.quarantine "/Applications/Task Trace.app"`

之后就能正常打开。

### 方式二：Homebrew

```sh
brew install --cask realjru/tap/task-trace
```

第一次打开同样按上面的步骤放行。

### 方式三：从源码构建

需要 Apple 命令行工具（提供 Swift 编译器），不下载任何第三方依赖：

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/Task Trace.app"
```

会安装到 `~/Applications/Task Trace.app`，替换前备份旧版。

## 第一次使用

1. 打开后先选语言（中文或 English）。
2. 应用会列出本机检测到的 AI 工具，以及每个工具要修改的配置文件；确认后为它们安装 hooks。每个文件改前先备份，只添加 Task Trace 的条目。
3. 个别工具需要你再确认一步：Codex 要在 Codex 里运行 `/hooks` 信任；Trae 要在它的设置里打开 Hooks。
4. **新开的会话**开始生效。

之后用菜单栏图标或快捷键 **Control–Option–T** 显示或隐藏窗口。菜单栏里还能切换「启用任务卡更新」（关闭时图标变成虚线）、切换维护范围、置顶窗口、重新检测 AI 工具、打开数据文件夹。

## 设置

| 设置 | 说明 |
| --- | --- |
| 语言 | 界面语言；任务卡也按这个语言写 |
| 启用任务卡更新 | 关闭后，AI 不再收到任务卡；会话仍会被记录 |
| 维护范围 | 所有任务（默认），或只维护固定的任务 |
| 任务名称 | 智能任务标题（AI 起的短名），或工具里原来的会话标题 |
| 采集范围 | 所有项目，或只记录指定项目文件夹里的会话（目前只限制 hooks；读取的历史会话不受这项限制） |
| AI 工具 | 每个工具一个开关：打开时先检测再安装 hooks，关闭时只移除 Task Trace 的 hooks（会先提醒你）；还有「重新检测」「添加其他工具…」 |
| 存储 | 数据位置和大小、打开文件夹、清理旧备份、卸载 |

「AI 工具」里每个工具的标签：**已安装**；**需要修复**（hooks 是旧版本，点「修复」）；**待启用**（已写入，等工具批准，比如 Codex 还没信任）；**已停用**（被工具自己的设置关掉了）；**未安装**（本机没找到这个工具）。鼠标移到标签上可以看到原因和检查了哪个文件。右侧的「上次 trace」是最近一次真正收到事件的时间，能直接说明 hooks 有没有在工作。

## 常见问题

**卡片一直没有更新？** 依次检查：

1. 设置 →「AI 工具」里这个工具的标签：「需要修复」就点修复；「待启用」按提示批准。
2. 「上次 trace」是不是很久以前：hooks 只对装好之后**新开的**会话生效。
3. 「启用任务卡更新」是否打开；「维护范围」是不是设成了只维护固定的任务。

**列表里找不到某个会话？** 它可能被当作脚本运行、子代理或临时会话默认隐藏了：点列表底部的「已隐藏 N 个自动化、临时目录或空会话」就能展开。

**会改动我的 AI 工具配置吗？** 只在你打开某个工具的开关时改动它的配置文件，改前备份，只添加或移除 Task Trace 自己的条目，不碰其他设置和工具的信任状态。

## 数据与隐私

- 数据保存在 `~/Library/Application Support/TaskTrace`，日志在 `~/Library/Logs/TaskTrace`。
- 升级需要改动数据库结构时，会先把完整数据库备份到 `backups/`；可以在设置 →「存储」里清理旧备份。
- 读取各工具的会话记录时只读，不修改它们的文件。
- Task Trace 不联网、不启动模型。任务卡作为提示词的一部分，经由你的 AI 工具发给它所用的模型。

## 卸载

在设置 →「存储」→「卸载 Task Trace…」里，从所有工具中移除 hooks，可以选择同时删除本机数据；完成后应用会移到废纸篓。

直接删除应用不会移除各工具里的 hooks：它们会一直留在配置文件里，只是每次都直接放行。

## 开发

```sh
sh scripts/build-desktop.sh                          # 构建到 .runtime/desktop/
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh                      # Swift 客户端测试
python3 tests/real_harness/run_eval.py --out .runtime/eval/<新目录>   # 真实宿主多轮评测，会消耗模型额度
sh scripts/package-release.sh --url-base <Releases 下载地址>        # DMG、ZIP、Homebrew cask，输出到 dist/
```

- 推送 `v*` 标签后，GitHub Actions 会构建并发布 macOS 安装包（`.github/workflows/release.yml`）；之后运行 `sh scripts/publish-cask.sh <标签>`，把新的 cask 更新到 Homebrew tap（[realjru/homebrew-tap](https://github.com/realjru/homebrew-tap)）。
- 代码结构：`plugins/task-trace/` 是 Python 后台服务与 hooks，`desktop/` 是 macOS 应用（Swift），`cross/` 是尚未发布的 Windows / Linux 版（见[说明](docs/cross-platform.md)）。
- 其他文档：[应用与后台服务](docs/desktop.md)（结构、文件位置、排障、截图用的演示数据）、[接入说明](docs/harnesses.md)、[归纳契约](docs/summary-contract.md)、[事件协议](docs/event-protocol.md)。

## 许可证

[MIT](LICENSE)
