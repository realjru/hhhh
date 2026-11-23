<div align="center">

<img src="docs/images/icon.png" width="112" alt="hhhh 图标">

# hhhh

**H**ooks-based **H**uman **H**arness **H**UD

**同时开着好几个 AI 编程任务？切回任何一个，几秒钟就能想起它在干什么。**

<a href="https://github.com/realjru/task-trace/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/task-trace?style=flat-square&label=%E4%B8%8B%E8%BD%BD" alt="下载最新版"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/AI%20%E5%B7%A5%E5%85%B7-15%20%E4%B8%AA-6f42c1?style=flat-square" alt="支持 15 个 AI 工具">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT 许可证"></a>

[为什么做](#为什么做这个) · [安装](#安装) · [卡片长什么样](#切回一个任务时) · [怎么工作](#它怎么工作) · [你的数据](#你说了算) · [支持的工具](#支持的-ai-工具) · [接入其他工具](#接入其他工具) · [常见问题](#常见问题) · [English](README.en.md)

<img src="docs/images/hhhh-zh.png" width="420" alt="hhhh 窗口：两个固定的任务都展开着，一个只有背景、现状、下一步三行，另一个还有一条带转向的路径；下方按工具分组列出其他同时进行的任务及各自的状态">

<sub>演示数据：4 个 AI 工具里同时进行的 6 个任务，有开发、做 PPT、写脚本、问问题、装软件。固定的两个：一个刚开始两轮，卡片只有三行字；另一个做了三周多，多一条路径，现在在等你决定。</sub>

</div>

## 为什么做这个

让 AI 写代码以后，人常常同时推进好几件事：一个会话在修 bug，一个在重构另一个项目，还有一个在整理文档。AI 干活时你去看别的，等切回来，得先把这个任务的上下文重新拼起来：

- 当初要做什么？
- 做到哪一步了，验证过没有？
- 之前定过什么，后来又改了什么？
- 它现在是在等我，还是还在跑？

答案都埋在长长的聊天记录里，每切换一次就要翻一遍。同时跑的任务越多，花在「回忆」上的时间就越多。

**hhhh 把这几个问题的答案放在每个会话的一张卡片上，所有卡片排在一个贴着屏幕边的小窗口里。** 名字是四个词的首字母：

| | |
| --- | --- |
| **H**ooks-based | 通过各个 AI 工具自带的 hooks 接入，不改工具本身，也不另起模型 |
| **H**uman **H**arness | AI 有它的 harness；这是给人用的那一个，帮你同时驾驭多个 AI 会话 |
| **H**UD | 一个抬眼就能看到的浮窗：不用切进每个会话，就知道它们各自到哪了 |

卡片由正在那个会话里干活的 AI 顺手更新，不用你记笔记。hhhh 自己不启动模型、不联网，数据只存在你的 Mac 上。

## 安装

> [!NOTE]
> 需要 macOS 14 或更新版本（Apple 芯片和 Intel 都支持），以及 Python 3.9+。装过 Apple 命令行工具（`xcode-select --install`）或 Homebrew 的 Python 就有；缺少时应用会提示你。

**Homebrew**

```sh
brew trust --cask realjru/tap/hhhh    # Homebrew 7 起，第三方 tap 里的 cask 要先信任；旧版本没有这个命令，跳过即可
brew install --cask realjru/tap/hhhh
```

**或者下载**：从 [Releases](https://github.com/realjru/task-trace/releases/latest) 下载 `hhhh-<版本>.dmg`，把 hhhh 拖进「应用程序」。

<details>
<summary>第一次打开时提示「无法验证开发者」</summary>

- **macOS 15 及以后**：先双击打开一次，在提示里点「完成」；然后打开「系统设置 → 隐私与安全性」，在页面下方找到 hhhh，点「仍要打开」并输入密码。这个按钮只在尝试打开后的一小时内出现。
- **macOS 14**：在「应用程序」里右键 hhhh →「打开」→「打开」。
- 也可以在终端运行：`xattr -dr com.apple.quarantine "/Applications/hhhh.app"`

之后就能正常打开。

</details>

<details>
<summary>从源码构建</summary>

需要 Apple 命令行工具（提供 Swift 编译器），不下载任何第三方依赖：

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/hhhh.app"
```

会安装到 `~/Applications/hhhh.app`，替换前备份旧版。

</details>

### 开始使用

1. 打开 hhhh，选择语言。
2. 它会列出本机找到的 AI 工具，以及每个工具要修改的配置文件。确认后安装 hooks：改前备份，只添加 hhhh 自己的条目。
3. Codex 还要在 Codex 里运行一次 `/hooks` 信任；Trae 要在它的设置里打开 Hooks。
4. 在这些工具里**新开一个会话**，它就会出现在列表里。

之后用菜单栏图标或 <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd> 显示或隐藏窗口。窗口顶部的图钉让它保持在最前；旁边的贴边按钮打开后，把窗口拖到屏幕左、右或上边缘，它会吸附并缩进边缘，鼠标碰到那条边时滑出来。

## 切回一个任务时

**先看哪个需要你。** 所有 AI 工具（Codex、Claude Code、Gemini CLI 等 15 个）的会话都在一个列表里：固定的任务置顶，其余按工具分组，每张卡片前有工具的小标签，可以搜索和筛选。每个任务只显示一个最要紧的状态：

| 状态 | 意思 |
| --- | --- |
| 待授权、待回答 | AI 停下来等你批准一个操作，或回答一个问题 |
| 等你决定 | 这一轮结束了，下一步要你来定 |
| 出错 | 这一轮因错误结束 |
| 进行中 | AI 正在干活，有子任务时显示个数 |
| 新回复 | AI 回复了，你还没看；列表上同时标「N 新」 |

**再展开卡片。** 卡片是三行字加一条路径，就是上面截图里的「开发 hhhh」。只有两三轮的短会话没有路径，只显示三行字，像截图里的「季度复盘 PPT」：

```text
◎ 做一个浮窗，切回 AI 会话时几秒想起它在干什么
⚑ 卡片更新和路径已完成，正在打磨界面和文档
↳ 等你确认 README 和截图后发布

●  设计任务卡               1 轮 · 10/30
●  接入各家 AI 工具          3 轮 · 10/30
⑂  转向：改由会话里的 AI 写卡片      11/6
●  重做卡片更新流程           3 轮 · 11/6
◉  打磨界面和文档            3 轮 · 11/16
```

<div align="center">
<img src="docs/images/card-parts-zh.png" width="640" alt="卡片的六个部分：名称、状态、背景、现状、下一步、路径">
</div>

| 你想知道 | 看卡片上的 |
| --- | --- |
| 这是干什么的？ | **背景**：整个项目做什么 |
| 做到哪了？ | **现状**：哪些大块已完成，正在做哪类事 |
| 接下来做什么？在等谁？ | **下一步**；在等你时，列表上显示「等你决定」 |
| 是怎么走到这里的？ | **路径**：几个大阶段按时间排开，最后一个是现在所处的阶段；方向变了的地方单独标一行「转向」 |

**需要细节时再往下看。** 单击某个阶段，能看到这一段里每一轮你说了什么，再点开一轮看完整原话；右键任务可以在终端里恢复原会话。

<div align="center">
<img src="docs/images/hhhh-path-zh.png" width="420" alt="路径上的「接入各家 AI 工具」阶段展开后，列出这一段里的三轮提问和日期">
</div>

### 一个例子：这张卡片三周里怎么变

截图里的「开发 hhhh」就是做这个应用本身的过程，卡片是这样一步步写出来的。你只管和 AI 说话，右边一列是 AI 顺手提交、通过校验后卡片上的变化：

| 时间 | 你对 AI 说 | 卡片上的变化 |
| --- | --- | --- |
| 第 1 天 | 同时开好几个 AI 会话，切回来老是忘了它在干嘛。做个小窗口，每个会话一张卡片 | 新建卡片。背景：做一个浮窗，切回 AI 会话时几秒想起它在干什么；现状：刚开始，正在设计任务卡的内容；下一步：确认卡片上放哪几项，**等你决定**；路径：设计任务卡 |
| 第 1 天 | 卡片只放背景、现状、下一步，别的都不要 | 现状：卡片内容已确定，正在接入各家 AI 工具；路径多一个阶段「接入各家 AI 工具」 |
| 第 3、5 天 | 先接 Codex 和 Claude Code；窗口能贴在屏幕边上 | **不变**。这是这个阶段里的细节，留在对话里 |
| 第 8 天 | 另起一个模型读聊天记录又慢又费钱，改成让会话里的 AI 自己写卡片 | 路径多一行「**转向**：改由会话里的 AI 写卡片」和新阶段「重做卡片更新流程」 |
| 第 10、13 天 | AI 写的内容要有校验；我手改过的内容锁住 | **不变** |
| 第 18 天 | 加一条路径，能看出任务是怎么走到今天的 | 现状：卡片更新和路径已完成，正在打磨界面和文档；路径多一个阶段「打磨界面和文档」 |
| 第 23 天 | 转向的图标方向反了 | **不变** |
| 今天 | README 和截图你看还缺什么？ | 下一步：等你确认 README 和截图后发布；列表上标出「等你决定」 |

10 轮对话，卡片只变了 5 次，背景一次都没变。三周多以后切回来，读三行字、看一眼路径，就知道它为什么做、做到哪、在等谁。

## 它怎么工作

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

hooks 是各个 AI 工具自带的扩展点：会话开始、你发消息、调用工具、回复完成时，工具会运行 hhhh 的一条命令。AI 只在任务的大方向、整体进度、下一步或阶段变了时才更新，每次提交整张卡。代码会检查：

- 背景、现状、下一步各一行，最多 32 个汉字，不能是清单；
- 阶段最多 12 个，每个最多 12 个汉字；「转向」另算，只有之后的工作方向因此不同才算转向，功能选择、参数、先后顺序都不算；
- 不写这一轮的具体功能、文件、数字、测试结果，这些留在对话里；
- 你锁定的内容 AI 改不了。

完整规则见[归纳契约](docs/summary-contract.md)和[提示词](plugins/task-trace/prompts/trace-summary.md)，真实多轮评测见[评测记录](docs/trace-evaluation.md)。

## 你说了算

**卡片上的每一处都能改。** 名称、背景、现状、下一步和路径上的每个节点都能双击修改；改过的内容自动锁定，AI 不再改写，随时可以解锁交还给 AI。路径上的节点还可以右键删除。每张卡片还有一块只有你能写的便签。

**存什么由你定。** 「设置 → 会话历史」决定每一轮对话保存哪些原话到本机：

| 选项 | 效果 |
| --- | --- |
| 只存你的提问（默认） | 阶段可以展开，看到每一轮你说了什么 |
| 提问和 AI 回复 | 展开后还能看到 AI 每一轮的最终回复 |
| 都不存 | 阶段无法展开；卡片照常更新 |

> [!IMPORTANT]
> **任务卡会发给你的 AI 工具所用的模型**：它和你的对话一起作为提示词发出。除此之外，hhhh 不向任何地方发送数据。

**数据只在你的 Mac 上。**

- 数据在 `~/Library/Application Support/TaskTrace`，日志在 `~/Library/Logs/TaskTrace`。
- 除了选「提问和 AI 回复」时，hooks 送来的事件处理完只留下标识信息，不保留提问、回复和工具调用的内容。
- 读取各工具的会话记录时只读，不修改它们的文件。
- 升级需要改动数据库结构时，会先把完整数据库备份到 `backups/`；可以在设置 →「存储」里清理旧备份。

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

- **没装 hooks 时**：Codex、Claude Code、Gemini CLI 的历史会话也会列出来（只读读取会话记录），但只有标题；展开显示「尚未启用任务卡更新，请在设置中启用」。打开这个工具的开关后，新开的会话才有卡片。
- **列表里没有的工具**：只要它有 hooks，就能自己接入并命名，见[接入其他工具](#接入其他工具)。
- **不支持**：Aider、Zed 没有 hooks；Cline CLI、Windsurf、Augment、Crush、Goose、iFlow CLI 的 hooks 输出进不了 AI 的上下文；Factory Droid 的交互界面必须登录 Factory 账号，无法验证，它的脚本模式（`droid exec`）也不触发发消息的 hook。

各工具的配置文件位置和检测方式见[接入说明](docs/harnesses.md)。

## 接入其他工具

列表里没有的工具，只要它能在会话的几个时刻运行一条命令，就能接进来，名字由你起。在 hhhh 的「设置 → AI 工具 → 添加其他工具…」里填好名字，会得到一段说明，复制给那个工具自己的 AI，让它照着把自己配好。说明的内容就是下面这份规范。

**1. 在这些时刻运行同一条命令**，把这个时刻的 JSON 从标准输入传进去：

```sh
/usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" \
  --harness <你起的名字> --format claude-code --event <事件名>
```

| 时刻 | 事件名 | 是否必须 |
| --- | --- | --- |
| 会话开始 | `SessionStart` | 必须 |
| 用户发出一条消息 | `UserPromptSubmit` | 必须 |
| 一轮回复结束 | `Stop` | 必须 |
| 即将运行一条 shell 命令 | `PreToolUse` | 有就接；开着沙箱的工具靠它保存卡片 |
| 这一轮因错误结束 | `StopFailure` | 有就接 |
| 会话结束 | `SessionEnd` | 有就接 |

**2. JSON 里带上这些字段**（写成 `sessionId`、`workdir` 这类常见拼法也认）：

| 字段 | 出现在 | 内容 |
| --- | --- | --- |
| `session_id` | 所有事件 | 会话的唯一标识 |
| `cwd` | 所有事件 | 项目文件夹 |
| `prompt` | `UserPromptSubmit` | 用户这条消息的原文 |
| `last_assistant_message` | `Stop` | AI 这一轮的最终回复 |
| `tool_name`、`tool_input` | `PreToolUse` | 工具名和它的参数 |

工具给的字段不全时，写一个小脚本补齐再调用这条命令。

**3. 把命令的输出交给 AI。** 在 `UserPromptSubmit` 上，命令会输出：

```json
{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "…"}}
```

`additionalContext` 是这个会话的任务卡和维护规则，必须进入 AI 的上下文，AI 才会更新卡片。工具的格式不同时，在小脚本里转换一下。其他事件输出 `{}`。

**4. 命令不会卡住你的工具。** Python 或 hhhh 不在时，它输出 `{}` 并正常退出。

**5. 完全没有 hooks 的工具**，可以改为每个事件往 `~/Library/Application Support/TaskTrace/inbox/<你起的名字>/events.jsonl` 追加一行 JSON，用 `hook_event_name` 写明事件名。这样能记录会话，但任务卡送不到 AI 手里，卡片不会自动更新。

**自测**：下面这条应该输出 `{}`。之后在那个工具里新开一个会话、发一条消息，它就会出现在 hhhh 的列表里。

```sh
echo '{"session_id":"hhhh-test","cwd":"'"$PWD"'"}' | /usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" --harness <你起的名字> --format claude-code --event SessionStart
```

## 常见问题

设置里每一项的含义见[设置说明](docs/settings.md)。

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

只在你打开某个工具的开关时，改动那个工具的配置文件：改前备份，只添加或移除 hhhh 自己的条目，不碰其他设置，也不改工具的信任状态。

Python 缺失、hhhh 已卸载或服务没有运行时，hooks 都直接放行，不影响你的 AI 工具。

</details>

<details>
<summary><b>列表里找不到某个会话？</b></summary>

脚本运行（`codex exec`、`claude -p`）、子代理、临时目录里的会话和空会话默认隐藏（不会删除）。点列表底部的「已隐藏 N 个自动化、临时目录或空会话」就能展开。

</details>

<details>
<summary><b>路径上的阶段和转向是什么？怎么回到原会话？</b></summary>

- 阶段是 AI 给任务划分的几个大阶段，只在主要工作变了时才增加；蓝点是现在所处的阶段，任务完成后变成对勾。返工和修补算在它所在的阶段里。
- 转向是方向变了的地方，夹在两个阶段之间，不占轮数。
- 右侧的「N 轮 · 日期」是这一段覆盖了多少轮对话、从哪天开始。
- 双击可以改写，改过的会锁定，AI 不再动它；右键可以删除。三轮以内的会话不显示路径。
- 单击一个阶段，里面每一轮显示你当时说了什么，点开看完整原话。保存哪些原话在「设置 → 会话历史」里选：只存你的提问（默认）、提问和 AI 回复、都不存；都不存时阶段无法展开。列表上的「N 新」表示有新的一轮，展开卡片即算已读。
- 每张卡片还有一块只有你能写的便签（右键「添加便签」）。
- 回到原会话：右键「在终端中恢复会话」，所有工具都一样，在项目文件夹里打开终端，运行这个工具自己的恢复命令。支持 Codex、Claude Code、Qwen Code、CodeBuddy、Copilot CLI、Junie、OpenCode、Kilo Code、Amp；Gemini CLI 只能按序号恢复，Cursor、Kiro、Devin 的会话可能来自编辑器，Trae、Cline 没有命令行，这几个不提供，免得打开错的会话。

</details>

<details>
<summary><b>怎么卸载？</b></summary>

在设置 →「存储」→「卸载 hhhh…」里，从所有工具中移除 hooks，可以选择同时删除本机数据；完成后应用会移到废纸篓。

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
- 文档：[设置说明](docs/settings.md)、[应用与后台服务](docs/desktop.md)、[接入说明](docs/harnesses.md)、[归纳契约](docs/summary-contract.md)、[事件协议](docs/event-protocol.md)。

## 许可证

[MIT](LICENSE)
