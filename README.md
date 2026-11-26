<div align="center">

<img src="docs/images/icon.png" width="112" alt="hhhh 图标">

# hhhh

**H**ooks-based **H**uman **H**arness **H**UD

**同时开着好几个 Claude Code、Codex 会话时，切回任何一个，几秒钟就能想起它在干什么。**

<a href="https://github.com/realjru/hhhh/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/hhhh?style=flat-square&label=%E4%B8%8B%E8%BD%BD" alt="下载最新版"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/Linux-x64-111111?style=flat-square&logo=linux&logoColor=white" alt="Linux x64">
<img src="https://img.shields.io/badge/AI%20%E5%B7%A5%E5%85%B7-15%20%E4%B8%AA-6f42c1?style=flat-square" alt="接入 15 个 AI 工具">

[安装](#安装) · [怎么工作](#它怎么工作) · [支持的工具](#支持的-ai-工具) · [常见问题](#常见问题) · [English](README.en.md)

<img src="docs/images/hhhh-zh.png" width="420" alt="hhhh 窗口：两个固定的任务都展开着，一个只有背景、现状、下一步三行，另一个还有一条带转向的路径；下方是另外两个任务和各自的状态">

</div>

## 它解决什么

用 AI 干活，常常同时开着好几个会话：一个在写代码，一个在做 PPT，一个在写文章。AI 忙的时候你去看别的，等切回来，得先翻聊天记录才想得起这个会话是干什么的、做到哪了、是不是在等你。

hhhh 是一个贴在屏幕边上的小窗口，每个会话一张卡片，写着这三件事。卡片由那个会话里的 AI 自己更新，你不用记笔记。

代价：要往你的 AI 工具配置里加 hooks（改前备份，可以一键移除），会话里会多用一些 token。细节见[常见问题](#常见问题)。

## 一张卡片

<div align="center">
<img src="docs/images/card-parts-zh.png" width="640" alt="卡片的六个部分：名称、状态、背景、现状、下一步、路径">
</div>

- **状态**在列表上就能看到：进行中（AI 在跑）、新回复（AI 说完了，等你看）、待回答（AI 在问你）、等你决定（下一步该你）、待授权（卡在权限确认）。后四个都在等你。
- **背景、现状、下一步**各一行，最多 32 个汉字或 64 个英文字母。
- **路径**是任务经过的几个大阶段，方向变了的地方标「转向」。点开一个阶段，能看到当时每一轮你说了什么。只有两三轮的短会话没有路径。
- 名称、背景、现状、下一步和路径里的阶段都能双击修改。你改过的内容会锁定，AI 不再改写。
- 重要的任务可以**固定**在列表最上面。「N 新」表示有你还没看的新回复。

## 安装

### macOS

需要 macOS 14 或更新版本，以及 Python 3（hooks 用它运行；装过 Xcode 命令行工具或 Homebrew 的 Mac 都有）。

```sh
brew install --cask realjru/tap/hhhh
```

也可以从 [Releases](https://github.com/realjru/hhhh/releases/latest) 下载 `hhhh-<版本>.dmg`，把 hhhh 拖进「应用程序」。

<details>
<summary>第一次打开时提示「无法验证开发者」</summary>

应用没有经过 Apple 公证。在终端运行下面这条命令，再打开即可：

```sh
xattr -dr com.apple.quarantine /Applications/hhhh.app
```

或者：先双击打开一次，再到「系统设置 → 隐私与安全性」页面下方点「仍要打开」。

</details>

### Linux

从 [Releases](https://github.com/realjru/hhhh/releases/latest) 下载 x64 安装包，自带 Python，不用另装：

- Ubuntu、Debian：`sudo apt install ./hhhh_<版本>_amd64.deb`，然后从应用菜单打开 hhhh。
- 其他发行版：`chmod +x hhhh_*.AppImage && ./hhhh_*.AppImage`。

托盘图标需要桌面支持状态栏图标（GNOME 要装 AppIndicator 扩展）。Linux 版没有全局快捷键和贴边隐藏；数据在 `~/.local/share/tasktrace`。

### 装好以后

1. 打开 hhhh。它会列出这台电脑上找到的 AI 工具，勾选要接入的，点「全部安装」。
2. 在这些工具里**新开一个会话**，它就出现在窗口里。个别工具要先批准 hooks，例如 Codex 要在 Codex 里运行一次 `/hooks`。

macOS 上用菜单栏图标或 <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd> 显示和隐藏窗口；打开工具栏上的「贴边自动隐藏」后，把窗口拖到屏幕左、右或上边缘，它会缩进去，鼠标碰到那条边再滑出来。Linux 上用托盘菜单里的「显示 / 隐藏」。

## 它怎么工作

```mermaid
flowchart LR
    A["你发一条消息"] --> B["hooks 把这个会话的<br>卡片交给 AI"]
    B --> C["AI 干活"]
    C --> D["任务有进展时<br>提交新卡片"]
    D --> E{"hhhh 校验"}
    E -- 通过 --> F["卡片更新"]
    E -- 退回 --> C
```

hooks 是各个 AI 工具自带的扩展点：你发消息、AI 回复完成时，工具会运行 hhhh 的一条命令。

- 卡片由正在干活的那个 AI 顺手写，hhhh 自己不调用任何模型。
- AI 只在大方向、整体进度或下一步变了时才更新卡片；太长或写成清单的内容，hhhh 会退回让它重写。
- 数据存在本机，hhhh 不联网。卡片只随你的消息发给你正在用的那个 AI 工具。
- hhhh 没开时 hooks 照常工作，卡片不会落下；hooks 出错时直接放行，不影响 AI 工具。

## 支持的 AI 工具

已实测可用：

- Codex
- Claude Code
- Gemini CLI
- Qwen Code
- GitHub Copilot CLI
- CodeBuddy Code
- OpenCode
- Kilo Code
- JetBrains Junie

已接入，尚未实测：

- Cline
- Cursor
- Devin
- Kiro
- Trae
- Amp

## 接入其他工具

列表里没有的工具，只要它有 hooks，就能接进来；它还得能把 hook 的输出交给 AI，卡片才会自动更新。把下面这段话发给那个工具里的 AI，把 `my-tool` 换成一个小写英文名（字母开头，可以带数字、`-`、`_`），它会自己完成配置。

<details>
<summary>复制这段提示词</summary>

```text
Please connect yourself (this AI tool) to hhhh, a task log running on this Mac. Use the tool id "my-tool".

1. Find how this tool runs shell commands on lifecycle events (hooks, callbacks, plugins), at the user level, and read its documentation or source if needed.
2. Register this command for each event below, passing the event's JSON on stdin and replacing EVENT with the hhhh name in brackets:
   /usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" --harness my-tool --format claude-code --event EVENT
   - a session starts [SessionStart]
   - the user sends a message [UserPromptSubmit]
   - a shell command is about to run, if available [PreToolUse]
   - the reply for a turn is finished [Stop]
   - the turn failed with an error, if available [StopFailure]
   - the session ends, if available [SessionEnd]
3. hhhh reads these fields when present (other spellings like sessionId or workdir also work): session_id, cwd, prompt (on UserPromptSubmit), last_assistant_message (on Stop), tool_name and tool_input (on PreToolUse). If the hook payload lacks them, write a small wrapper script that adds them and then calls the command.
4. On UserPromptSubmit the command prints {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"…"}}. If this tool can add hook output to your context, make sure that text reaches you (convert the format in a wrapper if needed). It is a task card with rules for keeping it up to date; follow them in later turns.
5. Back up every file before changing it, change nothing unrelated, and show me the diff. Then test it: echo '{"session_id":"hhhh-test","cwd":"'"$PWD"'"}' | /usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" --harness my-tool --format claude-code --event SessionStart  — it should print {}.
```

路径里的 `TaskTrace` 是 hhhh 的旧名。

</details>

这段话也可以在 hhhh 的「设置 → AI 工具 → 添加其他工具…」里生成，路径会按这台电脑填好；Linux 上，或者 Mac 没装 Xcode 命令行工具时，请用那里生成的。配好后在那个工具里新开一个会话，它就会出现在列表里。

## 常见问题

<details>
<summary><b>卡片一直没有更新？</b></summary>

1. hooks 只对装好之后**新开的**会话生效。
2. 打开「设置 → AI 工具」看这个工具的标签：「需要修复」就点「修复」；「待启用」按提示去工具里批准（Codex 要在 Codex 里运行一次 `/hooks`）。
3. 确认「设置」里的「启用任务卡更新」是打开的。

</details>

<details>
<summary><b>会多用多少 token？AI 会多做什么？</b></summary>

新会话的第一轮带一次规则，一千多 token，之后每 25 轮或上下文压缩后再带一次。其余每轮，卡片有变化时带上卡片（两三百 token），没变化时只有一行。OpenCode 和 Kilo Code 例外，每轮都带规则和卡片。任务有进展时，AI 会多运行一条提交卡片的命令，有的工具会为此询问一次授权。只想给重要任务用，可以在设置里把「维护范围」改成只维护固定的任务。

</details>

<details>
<summary><b>会保存我的对话吗？</b></summary>

默认只在本机保存你自己的提问，用来在路径里回看。可以在「设置 → 会话历史」里改成连 AI 的回复一起保存，或者都不保存。hhhh 还会只读地读取 Codex、Claude Code、Gemini CLI 留在本机的会话记录，把已有的会话也列进来。数据在 `~/Library/Application Support/TaskTrace`（TaskTrace 是 hhhh 的旧名），Linux 上在 `~/.local/share/tasktrace`。

</details>

<details>
<summary><b>会改动我的 AI 工具配置吗？</b></summary>

只在你打开某个工具的开关时改那个工具的配置文件：改前备份，只添加 hhhh 自己的条目。关闭开关时只移除这些条目。

</details>

<details>
<summary><b>列表里找不到某个会话？</b></summary>

脚本运行的会话、子代理、空会话默认隐藏。点列表最底下那一行展开。

</details>

<details>
<summary><b>怎么回到原来的会话？</b></summary>

右键卡片，选「在终端中恢复会话」；Linux 上也可以展开卡片，点 ⧉ 复制恢复命令，粘贴到终端。Gemini CLI、Cursor 这类不能按会话 ID 恢复的工具没有这一项。

</details>

<details>
<summary><b>怎么卸载？</b></summary>

在「设置 → 存储 → 卸载 hhhh…」里卸载：它先从所有工具中移除 hooks，macOS 上再把应用移到废纸篓。Linux 上之后还要自己运行 `sudo apt remove hhhh`，或者删掉 AppImage 文件。直接删除应用的话，hooks 还留在各工具的配置里，会继续运行、继续带卡片，所以请先在应用里卸载。

</details>

更多：[设置说明](docs/settings.md) · [各工具的接入细节](docs/harnesses.md) · [卡片的完整规则](docs/summary-contract.md)
