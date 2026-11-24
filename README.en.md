<div align="center">

<img src="docs/images/icon.png" width="112" alt="hhhh icon">

# hhhh

**H**ooks-based **H**uman **H**arness **H**UD

**Running several Claude Code or Codex sessions at once? Switch back to any of them and know where it stands in seconds.**

<a href="https://github.com/realjru/task-trace/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/task-trace?style=flat-square&label=download" alt="Download the latest release"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/Linux-x64-111111?style=flat-square&logo=linux&logoColor=white" alt="Linux x64">
<img src="https://img.shields.io/badge/AI%20tools-15-6f42c1?style=flat-square" alt="Connects 15 AI tools">

[Install](#install) · [How it works](#how-it-works) · [Supported tools](#supported-ai-tools) · [FAQ](#faq) · [中文](README.md)

<img src="docs/images/hhhh-en.png" width="420" alt="hhhh window: both pinned tasks are open, one with only its goal, status and next step, the other also with a path that has a pivot; below are two more tasks with their states">

</div>

## What it solves

Once AI does the work, you tend to run several things at once: one session writes code, one builds a slide deck, one drafts an article. While the AI is busy you look elsewhere, and when you switch back you first scroll the chat to remember:

- What is this session for?
- How far along is it?
- Is it waiting for me, or still running?

hhhh is a small window docked to the edge of your screen that keeps those answers on one card per session. The AI in that session updates its own card; you take no notes.

The cost: it adds hooks to your AI tools' config (backed up first; one click in Settings removes them); each message carries 200–300 extra tokens, and the first turn of a new session about a thousand more; now and then the AI runs one extra command, and some tools ask you to allow it once.

## One card

<div align="center">
<img src="docs/images/card-parts-en.png" width="640" alt="The six parts of a card: name, state, goal, status, next step, path">
</div>

- The **state** shows in the list: Working (the AI is running), Replied (it finished; your turn to read), Your call (it is asking you), Needs approval (stuck on a permission prompt). The last three wait on you.
- **Goal, status and next step** are one line each, at most 64 characters.
- The **path** is the few major stages the task went through, with a "Pivot" where the direction changed. Open a stage to see what you said in each of its turns. A short session of two or three turns has no path.
- Double-click anything to edit it. What you edit is locked, and the AI no longer rewrites it.
- **Pin** important tasks to the top of the list. "N new" means replies you have not looked at.

## Install

### macOS

Needs macOS 14 or later, and Python 3 (the hooks run on it; any Mac with the Xcode Command Line Tools or Homebrew has it).

```sh
brew install --cask realjru/tap/hhhh
```

Or download `hhhh-<version>.dmg` from [Releases](https://github.com/realjru/task-trace/releases/latest) and drag hhhh into Applications.

<details>
<summary>"Cannot verify the developer" on first launch</summary>

The app is not signed. Run this in Terminal, then open it again:

```sh
xattr -dr com.apple.quarantine /Applications/hhhh.app
```

Or: double-click it once, then click "Open Anyway" at the bottom of System Settings → Privacy & Security.

</details>

### Linux

Download an x64 package from [Releases](https://github.com/realjru/task-trace/releases/latest). Python is bundled.

- Ubuntu, Debian: `sudo apt install ./hhhh_<version>_amd64.deb`, then open hhhh from the application menu.
- Other distributions: `chmod +x hhhh_*.AppImage && ./hhhh_*.AppImage`.

The tray icon needs a desktop that shows status icons (GNOME needs the AppIndicator extension). The Linux app has no global shortcut or edge docking; its data lives in `~/.local/share/tasktrace`.

### After installing

1. Open hhhh. It lists the AI tools found on your computer; tick the ones to connect and click Install.
2. **Start a new session** in one of those tools, and it shows up in the window. A few tools need you to approve the hooks first; in Codex, run `/hooks` once.

On macOS, show or hide the window from the menu bar icon or with <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd>; drag the window to a screen edge and it tucks away, then touch that edge with the pointer and it slides out. On Linux, click the tray icon.

## How it works

```mermaid
flowchart LR
    A["You send a message"] --> B["Hooks hand the AI<br>this session's card"]
    B --> C["The AI works"]
    C --> D["When the task moves on,<br>it submits a new card"]
    D --> E{"hhhh checks it"}
    E -- passes --> F["Card updated"]
    E -- sent back --> C
```

Hooks are extension points built into each AI tool: when you send a message and when the AI finishes a reply, the tool runs an hhhh command.

- **No second model.** The AI doing the work writes the card as it goes; hhhh itself calls no model.
- **No running log.** The AI updates the card only when the direction, overall progress or next step changes; text that is too long or written as a list is sent back by hhhh to be rewritten.
- **Data stays on your Mac.** hhhh makes no network requests. The card travels only with your message to the AI tool you are using, nowhere else.
- **Never in the way.** When hhhh is closed or uninstalled, the hooks let everything through.

## Supported AI tools

Tested and working:

- Codex
- Claude Code
- Gemini CLI
- Qwen Code
- GitHub Copilot CLI
- CodeBuddy Code
- OpenCode
- Kilo Code
- JetBrains Junie

Connected, not yet tested:

- Cline
- Cursor
- Devin
- Kiro
- Trae
- Amp

## Connecting another tool

A tool that is not in the list can be connected if it has hooks. Send the text below to the AI in that tool, replacing `my-tool` with the name you want shown, and it sets itself up.

<details>
<summary>Copy this prompt</summary>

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
4. On UserPromptSubmit the command prints {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"…"}}. Make sure that text reaches your context (convert the format in a wrapper if needed). It is a task card with rules for keeping it up to date; follow them in later turns.
5. Back up every file before changing it, change nothing unrelated, and show me the diff. Then test it: echo '{"session_id":"hhhh-test","cwd":"'"$PWD"'"}' | /usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" --harness my-tool --format claude-code --event SessionStart  — it should print {}.
```

`TaskTrace` in the paths is hhhh's former name. These are the macOS paths; on Linux, use the text the app generates.

</details>

The same text can be generated and copied in hhhh under Settings → AI tools → Add another tool…. Once set up, start a new session in that tool and it appears in the list.

## FAQ

<details>
<summary><b>The card never updates.</b></summary>

1. Hooks only take effect in sessions **started after** they were installed.
2. Open Settings → AI tools and look at the tool's tag: for "Needs repair", click "Repair"; for "Not enabled", approve the hooks in the tool as prompted (in Codex, run `/hooks` once).
3. Make sure "Update task cards" in Settings is on.

</details>

<details>
<summary><b>How many extra tokens? What else does the AI do?</b></summary>

Each message carries one card, usually 200–300 tokens; when the task moves on, the AI runs one extra command to submit the card, and some tools ask you to allow it once. The first turn of a new session also carries the rules, about a thousand tokens more. To use it only for important tasks, set "Cards for" in Settings to pinned tasks only.

</details>

<details>
<summary><b>Does it keep my conversations?</b></summary>

By default only your own prompts are kept, on your Mac, so you can look back at them in the path. Settings → History can keep the AI's replies too, or nothing at all. Data lives in `~/Library/Application Support/TaskTrace` (TaskTrace is hhhh's former name), or `~/.local/share/tasktrace` on Linux.

</details>

<details>
<summary><b>Will it change my AI tools' configuration?</b></summary>

Only the config file of a tool you switch on: it is backed up first, and only hhhh's own entries are added. Switching the tool off removes just those entries.

</details>

<details>
<summary><b>A session is missing from the list.</b></summary>

Scripted sessions, subagents and empty sessions are hidden by default. Click "N hidden…" at the bottom of the list to show them.

</details>

<details>
<summary><b>How do I get back to the original session?</b></summary>

Right-click the card and choose "Resume Session in Terminal". On Linux, open the card, click "Copy resume command" and paste it into a terminal.

</details>

<details>
<summary><b>How do I uninstall it?</b></summary>

Use Settings → Storage → Uninstall hhhh…; it first removes the hooks from every tool. If you just delete the app, the hooks stay in each tool's config (harmlessly).

</details>

More: [settings](docs/settings.en.md) · [per-tool integration notes](docs/harnesses.md) (Chinese) · [the card's full rules](docs/summary-contract.md) (Chinese)
