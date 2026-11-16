<div align="center">

<img src="docs/images/icon.png" width="112" alt="Task Trace 图标">

# Task Trace · 任务脉络

**同时开着好几个 AI 编程任务？切回任何一个，几秒钟就能想起它在干什么。**

<a href="https://github.com/realjru/task-trace/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/task-trace?style=flat-square&label=%E4%B8%8B%E8%BD%BD" alt="下载最新版"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/AI%20%E5%B7%A5%E5%85%B7-15%20%E4%B8%AA-6f42c1?style=flat-square" alt="支持 15 个 AI 工具">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT 许可证"></a>

[为什么做](#为什么做这个) · [安装](#安装) · [支持的工具](#支持的-ai-工具) · [常见问题](#常见问题) · [English](README.en.md)

<img src="docs/images/task-trace-zh.png" width="420" alt="Task Trace 窗口：展开的任务显示背景、现状、下一步和阶段，下方按工具分组列出其他同时进行的任务及各自的状态">

<sub>演示数据：同时进行的 6 个任务。展开的那个在等你决定；其余的有的在等授权、有新回复，有的还在运行。</sub>

</div>

## 为什么做这个

让 AI 写代码以后，人常常同时推进好几件事：一个会话在修 bug，一个在重构另一个项目，还有一个在整理文档。AI 干活时你去看别的，等切回来，得先把这个任务的上下文重新拼起来：

- 当初要做什么？
- 做到哪一步了，验证过没有？
- 之前定过什么，后来又改了什么？
- 它现在是在等我，还是还在跑？

答案都埋在长长的聊天记录里，每切换一次就要翻一遍。同时跑的任务越多，花在「回忆」上的时间就越多。

**Task Trace 把这几个问题的答案放在每个会话的一张卡片上。** 卡片由正在那个会话里干活的 AI 顺手更新，不用你记笔记；Task Trace 自己不启动模型、不联网，数据只存在你的 Mac 上。

## 切回一个任务时

**先看哪个需要你。** 所有 AI 工具（Codex、Claude Code、Gemini CLI 等 15 个）的会话都在一个列表里：固定的任务置顶，其余按工具分组，可以搜索和筛选。每个任务只显示一个最要紧的状态：待授权、待回答、等你决定、出错、新回复、进行中……有新进展的会标「N 新」。

**再展开卡片。** 卡片只有三行和一条阶段线，像这样：

> ◎ 制作一个交互方式类似微信的多 agent 协作平台
> ⚑ 桌面端和 TUI 应用主体已完成，正在优化和测试
> ↳ 对测试效果不佳的现状进行策略调整
>
> ● 开发桌面端与 TUI　● 优化交互设计及 UI　**● 测试**

| 你想知道 | 看卡片上的 |
| --- | --- |
| 这是干什么的？ | **背景**：整个项目做什么 |
| 做到哪了？ | **现状**：哪些大块已完成，正在做哪类事 |
| 接下来做什么？在等谁？ | **下一步**；在等你时，列表上显示「等你决定」 |
| 是怎么走到这里的？ | **阶段**：几个大阶段按时间排开，最后一个是现在所处的阶段 |

**需要细节时再往下看。** 点开卡片底部的「对话 N 轮」，能看到每一轮你说了什么，再点开一轮看完整原话；右键任务可以在终端里恢复原会话。

## 卡片是谁写的

最清楚这一轮做了什么的，是正在那个会话里干活的 AI。所以由它来更新卡片，不另起模型重读聊天记录：

```mermaid
flowchart LR
    A["你发一条消息"] --> B["hooks 把这个会话的<br>任务卡交给 AI"]
    B --> C["AI 干活"]
    C --> D["有变化时，回复前<br>提交整张卡"]
    D --> E{"代码校验"}
    E -- 通过 --> F["任务卡更新"]
    E -- 退回并说明原因 --> C
```

hooks 是各个 AI 工具自带的扩展点：会话开始、你发消息、调用工具、回复完成时，工具会运行 Task Trace 的一条命令。AI 只在任务的大方向、整体进度、下一步或阶段变了时才更新，每次提交整张卡。代码会检查：

- 背景、现状、下一步各一行，最多 32 个汉字，不能是清单；阶段最多 6 个，每个最多 12 个汉字；
- 不写这一轮的具体功能、文件、数字、测试结果，这些留在对话里；
- 你锁定的内容 AI 改不了。

**你说了算。** 名称、背景、现状、下一步都能双击修改；改过的内容自动锁定，AI 不再改写，随时可以解锁交还给 AI。

> [!IMPORTANT]
> **任务卡会发给你的 AI 工具所用的模型**：它和你的对话一起作为提示词发出。除此之外，Task Trace 不向任何地方发送数据。

完整规则见[归纳契约](docs/summary-contract.md)和[提示词](plugins/task-trace/prompts/trace-summary.md)，真实多轮评测见[评测记录](docs/trace-evaluation.md)。

## 支持的 AI 工具

✅ 用真实模型跑通完整一轮（卡片送到 AI，AI 提交的更新被接受）　🟡 部分实测　📄 还没用真实模型测过，只验证了安装与移除

| 工具 | 验证 | 说明 |
| --- | :---: | --- |
| Codex（CLI / Desktop） | ✅ | 真实模型多轮更新；也读取历史会话；需要在 Codex 里 `/hooks` 信任一次 |
| Claude Code | ✅ | 日常使用中实测；也读取历史会话；更新命令自动放行 |
| GitHub Copilot CLI、CodeBuddy Code | ✅ | 用 DeepSeek 在 Linux 容器里实测，不需要 GitHub / 腾讯账号；更新命令自动放行 |
| Qwen Code、OpenCode、Kilo Code | ✅ | 用 DeepSeek 在 Linux 容器里实测 |
| JetBrains Junie | ✅ | 用 DeepSeek 实测；需要 Junie 26.11 或更新版本（更早的版本不运行 hooks） |
| Gemini CLI | ✅ | 经协议转换代理用 DeepSeek 实测，Gemini 模型本身未测；也读取历史会话 |
| Cline（VS Code 插件） | 📄 | 插件在 VS Code 等编辑器里运行，还没有实测 |
| Cursor、Devin、Kiro、Trae、Amp | 📄 | 都必须登录厂商账号才能调用模型。Trae 需要在它的设置里打开 Hooks |

- **没装 hooks 时**：Codex、Claude Code、Gemini CLI 的历史会话也会列出来（只读读取会话记录），但没有 AI 维护卡片，只能看对话记录。
- **列表里没有的工具**：只要它有 hooks，就能在设置 →「AI 工具」→「添加其他工具…」里接入，可以复制一段说明给那个工具的 AI，让它自己完成配置。
- **不支持**：Aider、Zed 没有 hooks；Cline CLI、Windsurf、Augment、Crush、Goose、iFlow CLI 的 hooks 输出进不了 AI 的上下文；Factory Droid 的交互界面必须登录 Factory 账号，无法验证，它的脚本模式（`droid exec`）也不触发发消息的 hook。

各工具的配置文件位置和检测方式见[接入说明](docs/harnesses.md)。

## 安装

> [!NOTE]
> 需要 macOS 14 或更新版本（Apple 芯片和 Intel 都支持），以及 Python 3.9+。装过 Apple 命令行工具（`xcode-select --install`）或 Homebrew 的 Python 就有；缺少时应用会提示你。

**Homebrew**

```sh
brew trust --cask realjru/tap/task-trace    # Homebrew 7 起，第三方 tap 里的 cask 要先信任；旧版本没有这个命令，跳过即可
brew install --cask realjru/tap/task-trace
```

**或者下载**：从 [Releases](https://github.com/realjru/task-trace/releases/latest) 下载 `Task-Trace-<版本>.dmg`，把 Task Trace 拖进「应用程序」。

<details>
<summary>第一次打开时提示「无法验证开发者」</summary>

- **macOS 15 及以后**：先双击打开一次，在提示里点「完成」；然后打开「系统设置 → 隐私与安全性」，在页面下方找到 Task Trace，点「仍要打开」并输入密码。这个按钮只在尝试打开后的一小时内出现。
- **macOS 14**：在「应用程序」里右键 Task Trace →「打开」→「打开」。
- 也可以在终端运行：`xattr -dr com.apple.quarantine "/Applications/Task Trace.app"`

之后就能正常打开。

</details>

<details>
<summary>从源码构建</summary>

需要 Apple 命令行工具（提供 Swift 编译器），不下载任何第三方依赖：

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/Task Trace.app"
```

会安装到 `~/Applications/Task Trace.app`，替换前备份旧版。

</details>

### 开始使用

1. 打开 Task Trace，选择语言。
2. 它会列出本机找到的 AI 工具，以及每个工具要修改的配置文件。确认后安装 hooks：改前备份，只添加 Task Trace 自己的条目。
3. Codex 还要在 Codex 里运行一次 `/hooks` 信任；Trae 要在它的设置里打开 Hooks。
4. 在这些工具里**新开一个会话**，它就会出现在列表里。

之后用菜单栏图标或 <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd> 显示或隐藏窗口。窗口顶部的图钉让它保持在最前；旁边的贴边按钮打开后，把窗口拖到屏幕左、右或上边缘，它会吸附并缩进边缘，鼠标碰到那条边时滑出来。

## 常见问题

<details>
<summary><b>卡片一直没有更新？</b></summary>

依次检查：

1. 设置 →「AI 工具」里这个工具的标签：「需要修复」就点「修复」；「待启用」按提示去工具里批准。
2. 「上次 trace」是不是很久以前：hooks 只对装好之后**新开的**会话生效。
3. 「启用任务卡更新」是否打开；「维护范围」是不是设成了只维护固定的任务。

</details>

<details>
<summary><b>会多用多少 token？AI 每轮都要我批准吗？</b></summary>

- 每条消息多带一张任务卡，一般两三百 token，内容多的任务约 1.5 千；新会话的第一轮和之后每 25 轮，还会再带一次完整规则（约 1 千多）。只想给重要任务用的话，可以在设置里把「维护范围」改成只维护固定的任务。
- AI 每轮会多运行一条更新命令。Claude Code、OpenCode 自动放行；为 Kilo Code 打开 hooks 时，会加一条只放行这条命令的规则；其他工具按它们自己的权限设置，可能会询问。

</details>

<details>
<summary><b>会改动我的 AI 工具配置吗？出问题会不会卡住工具？</b></summary>

只在你打开某个工具的开关时，改动那个工具的配置文件：改前备份，只添加或移除 Task Trace 自己的条目，不碰其他设置，也不改工具的信任状态。

Python 缺失、Task Trace 已卸载或服务没有运行时，hooks 都直接放行，不影响你的 AI 工具。

</details>

<details>
<summary><b>列表里找不到某个会话？</b></summary>

脚本运行（`codex exec`、`claude -p`）、子代理、临时目录里的会话和空会话默认隐藏（不会删除）。点列表底部的「已隐藏 N 个自动化、临时目录或空会话」就能展开。

</details>

<details>
<summary><b>阶段和「对话」是什么？怎么回到原会话？</b></summary>

- 阶段是 AI 给任务划分的几个大阶段，只在主要工作变了时才增加；蓝点是现在所处的阶段。
- 「对话 N 轮」默认折叠，里面每一轮显示你当时说了什么，点开看完整原话。列表上的「N 新」表示有新的一轮，展开卡片即算已读。
- 每张卡片还有一块只有你能写的便签（右键「添加便签」）。
- 回到原会话：右键「在终端中恢复会话」，所有工具都一样，在项目文件夹里打开终端，运行这个工具自己的恢复命令。支持 Codex、Claude Code、Qwen Code、CodeBuddy、Copilot CLI、Junie、OpenCode、Kilo Code、Amp；Gemini CLI 只能按序号恢复，Cursor、Kiro、Devin 的会话可能来自编辑器，Trae、Cline 没有命令行，这几个不提供，免得打开错的会话。

</details>

<details>
<summary><b>设置里各项是什么意思？</b></summary>

| 设置 | 说明 |
| --- | --- |
| 语言 | 界面语言；任务卡也按这个语言写 |
| 启用任务卡更新 | 关闭后，AI 不再收到任务卡，会话仍会被记录；菜单栏图标变成虚线 |
| 维护范围 | 所有任务（默认），或只维护固定的任务 |
| 任务名称 | 智能任务标题（AI 起的短名），或工具里原来的会话标题 |
| 采集范围 | 所有项目，或只记录指定项目文件夹里的会话（目前只限制 hooks；读取的历史会话不受这项限制） |
| AI 工具 | 每个工具一个开关：打开时先检测再安装 hooks，关闭时只移除 Task Trace 的 hooks；还有「重新检测」「添加其他工具…」 |
| 存储 | 数据位置和大小、打开文件夹、清理旧备份、卸载 |

「AI 工具」里每个工具的标签：**已安装**；**需要修复**（hooks 是旧版本，点「修复」）；**待启用**（已写入，等工具批准，比如 Codex 还没信任）；**已停用**（被工具自己的设置关掉了）；**未安装**（本机没找到这个工具）。鼠标移到标签上可以看到原因。右侧的「上次 trace」是最近一次收到事件的时间，能直接看出 hooks 有没有在工作。

</details>

<details>
<summary><b>数据存在哪？</b></summary>

- 数据在 `~/Library/Application Support/TaskTrace`，日志在 `~/Library/Logs/TaskTrace`。
- 升级需要改动数据库结构时，会先把完整数据库备份到 `backups/`；可以在设置 →「存储」里清理旧备份。
- 读取各工具的会话记录时只读，不修改它们的文件。

</details>

<details>
<summary><b>怎么卸载？</b></summary>

在设置 →「存储」→「卸载 Task Trace…」里，从所有工具中移除 hooks，可以选择同时删除本机数据；完成后应用会移到废纸篓。

直接删除应用不会移除各工具里的 hooks：它们会一直留在配置文件里，只是每次都直接放行。

</details>

## 参与开发

```sh
sh scripts/build-desktop.sh                          # 构建到 .runtime/desktop/
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh                      # Swift 客户端测试
```

- 代码结构：`plugins/task-trace/` 是 Python 后台服务与 hooks，`desktop/` 是 macOS 应用（Swift），`cross/` 是尚未发布的 Windows / Linux 版（见[说明](docs/cross-platform.md)）。
- 发布：推送 `v*` 标签后，GitHub Actions 构建并发布安装包；之后运行 `sh scripts/publish-cask.sh <标签>` 更新 [Homebrew tap](https://github.com/realjru/homebrew-tap)。
- 文档：[应用与后台服务](docs/desktop.md)、[接入说明](docs/harnesses.md)、[归纳契约](docs/summary-contract.md)、[事件协议](docs/event-protocol.md)。

## 许可证

[MIT](LICENSE)
