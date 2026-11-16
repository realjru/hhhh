<div align="center">

<img src="docs/images/icon.png" width="112" alt="Task Trace icon">

# Task Trace

**Running several AI coding tasks at once? Switch back to any of them and know where it stands in seconds.**

<a href="https://github.com/realjru/task-trace/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/task-trace?style=flat-square&label=download" alt="Download the latest release"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/AI%20tools-15-6f42c1?style=flat-square" alt="Works with 15 AI tools">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT license"></a>

[Why](#why) · [Install](#install) · [Supported tools](#supported-ai-tools) · [FAQ](#faq) · [中文](README.md)

<img src="docs/images/task-trace-en.png" width="420" alt="Task Trace window: the open task shows its goal, status, next step and stages; below, the other tasks in flight are grouped by tool, each with its status">

<sub>Demo data: six tasks in flight. The open one is waiting for your decision; among the others, one needs an approval, one has a new reply, and one is still running.</sub>

</div>

## Why

With AI doing the coding, it's normal to have several things going at once: one session fixing a bug, another refactoring a different project, a third cleaning up docs. While one AI works you look at another, and when you switch back you first have to rebuild that task's context:

- What was this for?
- How far did it get, and was that verified?
- What did we decide, and what changed since?
- Is it waiting on me, or still running?

The answers are buried in long chat logs, and you dig through them on every switch. The more tasks you run at once, the more time goes into remembering.

**Task Trace puts the answers on one card per session.** The AI working in that session keeps the card up to date, so you don't take notes. Task Trace itself never starts a model, never goes online, and keeps everything on your Mac.

## Switching back to a task

**First, see what needs you.** Sessions from every AI tool (Codex, Claude Code, Gemini CLI and 12 more) share one list: pinned tasks on top, the rest grouped by tool, with search and filters. Each task shows only its most urgent status: Needs approval, Needs answer, Your call, Failed, New reply, Working… "N new" marks new progress.

**Then open the card.** It is three lines and a line of stages, like this:

> ◎ A WeChat-like app where several AI agents work together
> ⚑ The desktop and terminal apps are mostly done; polishing and testing
> ↳ Rethink the approach where testing went badly
>
> ● Build desktop and TUI　● Polish the UI　**● Test**

| You want to know | Look at |
| --- | --- |
| What is this for? | **Goal**: what the whole project makes |
| How far along is it? | **Status**: which big parts are done and what kind of work is going on |
| What's next, and who is it waiting on? | **Next step**; when it waits on you, the list says "Your call" |
| How did it get here? | **Stages**: the task's major stages in order; the last one is where it is now |

**Dig deeper only when you need to.** Open "N turns" at the bottom of the card to see what you said in each turn, and open a turn for the full text; right-click the task to resume the original session in Terminal.

## Who writes the card

The one that knows best what just happened is the AI working in that session, so it updates the card. No second model re-reads your chats:

```mermaid
flowchart LR
    A["You send a message"] --> B["Hooks hand the AI<br>this session's card"]
    B --> C["The AI works"]
    C --> D["If anything changed, it submits<br>the whole card before replying"]
    D --> E{"Checked by code"}
    E -- passes --> F["Card updated"]
    E -- sent back with the reason --> C
```

Hooks are extension points built into each AI tool: when a session starts, when you send a message, when it runs a tool and when it finishes a reply, the tool runs a Task Trace command. The AI updates the card only when the task's direction, overall progress, next step or stage changes, and sends the whole card each time. Code checks that:

- goal, status and next step are one line each, at most 64 Latin (32 Chinese) characters, not a list; at most 6 stages of up to 24 Latin (12 Chinese) characters;
- nothing specific from the turn is named (features, files, numbers, test results): those stay in the conversation;
- the AI cannot change what you locked.

**You have the last word.** Double-click the name, goal, status or next step to edit it. Edited text is locked and the AI no longer rewrites it; unlock it any time to hand it back.

> [!IMPORTANT]
> **The card is sent to the model your AI tool uses**, as part of the prompt alongside your conversation. Apart from that, Task Trace sends nothing anywhere.

The full rules are in the [summary contract](docs/summary-contract.md) (Chinese) and the [prompt](plugins/task-trace/prompts/trace-summary.md); the multi-turn evaluation with real tools is in the [evaluation notes](docs/trace-evaluation.md) (Chinese).

## Supported AI tools

✅ A full turn with a real model (the card reaches the AI and its update is accepted)　🟡 Partly tested　📄 Not yet tested with a real model; only install and removal verified

| Tool | Tested | Notes |
| --- | :---: | --- |
| Codex (CLI / Desktop) | ✅ | Multi-turn updates with a real model; also reads past sessions; run `/hooks` in Codex once to trust it |
| Claude Code | ✅ | Tested in daily use; also reads past sessions; the update command is allowed automatically |
| GitHub Copilot CLI, CodeBuddy Code | ✅ | Tested with DeepSeek in a Linux container, no GitHub / Tencent account needed; the update command is allowed automatically |
| Qwen Code, OpenCode, Kilo Code | ✅ | Tested with DeepSeek in a Linux container |
| JetBrains Junie | ✅ | Tested with DeepSeek; needs Junie 26.11 or later (earlier versions don't run hooks) |
| Gemini CLI | ✅ | Tested with DeepSeek through a protocol-translating proxy; Gemini models themselves untested; also reads past sessions |
| Cline (VS Code extension) | 📄 | Runs inside VS Code and similar editors; not tested yet |
| Cursor, Devin, Kiro, Trae, Amp | 📄 | All require a vendor login to call a model. Trae needs Hooks turned on in its settings |

- **Without hooks**: past Codex, Claude Code and Gemini CLI sessions are listed too (their session records are read, never modified), but no AI keeps their cards; only the turns are shown.
- **A tool not in the list**: if it has hooks, connect it under Settings → "AI tools" → "Add another tool…", which can give you instructions to paste to that tool's AI so it sets itself up.
- **Not supported**: Aider and Zed have no hooks; the hook output of Cline CLI, Windsurf, Augment, Crush, Goose and iFlow CLI never reaches the AI's context; Factory Droid's interactive UI needs a Factory account so it can't be verified, and its scripted mode (`droid exec`) sends no prompt event.

Config file locations and detection details are in the [integration notes](docs/harnesses.md) (Chinese).

## Install

> [!NOTE]
> Requires macOS 14 or later (Apple silicon or Intel) and Python 3.9+. Apple's Command Line Tools (`xcode-select --install`) or a Homebrew Python provide it; the app tells you if it's missing.

**Homebrew**

```sh
brew trust --cask realjru/tap/task-trace    # Homebrew 7+ requires trusting casks from third-party taps; skip on older versions
brew install --cask realjru/tap/task-trace
```

**Or download** `Task-Trace-<version>.dmg` from [Releases](https://github.com/realjru/task-trace/releases/latest) and drag Task Trace into Applications.

<details>
<summary>macOS says it can't verify the developer</summary>

- **macOS 15 and later**: open the app once and click "Done" on the warning. Then open System Settings → Privacy & Security, find Task Trace near the bottom, click "Open Anyway" and enter your password. The button only appears for about an hour after you try to open the app.
- **macOS 14**: right-click Task Trace in Applications → Open → Open.
- Or in Terminal: `xattr -dr com.apple.quarantine "/Applications/Task Trace.app"`

After that it opens normally.

</details>

<details>
<summary>Build from source</summary>

Needs Apple's Command Line Tools (for the Swift compiler); nothing else is downloaded:

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/Task Trace.app"
```

It installs to `~/Applications/Task Trace.app` and backs up the previous version first.

</details>

### First run

1. Open Task Trace and choose a language.
2. It lists the AI tools it found and the config file it will change for each. Confirm to install the hooks: every file is backed up first, and only Task Trace's own entries are added.
3. In Codex, also run `/hooks` once and trust Task Trace; in Trae, turn on Hooks in its settings.
4. **Start a new session** in those tools and it shows up in the list.

Show or hide the window from the menu bar icon or with <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd>. The pin at the top keeps the window in front. With the edge button next to it turned on, drag the window to the left, right or top screen edge: it docks there and slides away, and comes back when the pointer touches that edge.

## FAQ

<details>
<summary><b>The card never updates.</b></summary>

Check, in order:

1. The tool's tag under Settings → "AI tools": "Needs repair" → click Repair; "Not enabled" → approve it in the tool as described.
2. Whether "Last trace" is long ago: hooks only apply to sessions **started after** they were installed.
3. Whether "Update task cards" is on, and whether "Cards for" is set to pinned tasks only.

</details>

<details>
<summary><b>How many extra tokens? Will the AI ask me to approve something every turn?</b></summary>

- Each message carries the card, usually 200–300 tokens and about 1,500 for a large task. The first turn of a new session, and every 25th turn after it, also carries the full rules (a little over 1,000). To keep cards only for the tasks that matter, set "Cards for" to pinned tasks.
- The AI runs one extra update command per turn. Claude Code and OpenCode allow it automatically; turning on hooks for Kilo Code adds a rule that allows exactly this command; other tools follow their own permission settings and may ask.

</details>

<details>
<summary><b>Will it change my AI tools' configuration? Can it get in their way?</b></summary>

Only when you turn on a tool's switch, and only that tool's config file: it's backed up first, and only Task Trace's own entries are added or removed. Other settings and the tool's trust state are left alone.

If Python is missing, Task Trace is uninstalled or its service isn't running, the hooks simply let everything through.

</details>

<details>
<summary><b>A session is missing from the list.</b></summary>

Scripted runs (`codex exec`, `claude -p`), sub-agents, sessions in scratch folders and empty sessions are hidden by default (not deleted). Click "N automated, scratch or empty sessions hidden" at the bottom of the list to show them.

</details>

<details>
<summary><b>What are stages and turns? How do I get back to the session?</b></summary>

- Stages are the task's major periods of work as the AI names them; a stage is added only when the main activity changes. The blue dot is the current stage.
- "N turns" is folded by default: each turn shows what you said; open one for the full text. "N new" in the list marks a new turn; opening the card marks it read.
- Each card also has a note only you can write (right-click → Add Note).
- Back to the session: right-click → "Resume Session in Terminal", the same for every tool: it opens Terminal in the project folder and runs that tool's own resume command. Available for Codex, Claude Code, Qwen Code, CodeBuddy, Copilot CLI, Junie, OpenCode, Kilo Code and Amp. Gemini CLI resumes by list position only, Cursor, Kiro and Devin sessions may come from their editors, and Trae and Cline have no CLI, so they don't offer it rather than open the wrong session.

</details>

<details>
<summary><b>What do the settings do?</b></summary>

| Setting | What it does |
| --- | --- |
| Language | The app's language; cards are written in it too |
| Update task cards | When off, the AI no longer receives cards; sessions are still recorded, and the menu bar icon turns dashed |
| Cards for | All tasks (default), or only pinned tasks |
| Task name | Smart task title (a short name from the AI), or the tool's original session title |
| Capture | All projects, or only sessions in selected project folders (currently this limits hooks only; past sessions read from disk are not filtered) |
| AI tools | A switch per tool: turning it on detects the tool, then installs hooks; turning it off removes only Task Trace's hooks. Also "Detect again" and "Add another tool…" |
| Storage | Where data lives and how big it is, Open folder, Clean up old backups…, Uninstall Task Trace… |

Tags next to each tool under "AI tools": **Installed**; **Needs repair** (the hooks are outdated, click "Repair"); **Not enabled** (written, waiting for the tool's approval, e.g. Codex hasn't trusted them yet); **Disabled** (turned off by the tool's own settings); **Not installed** (the tool wasn't found). Hover a tag to see why. "Last trace" on the right is when an event last arrived, the plainest sign of whether the hooks are working.

</details>

<details>
<summary><b>Where is my data?</b></summary>

- Data lives in `~/Library/Application Support/TaskTrace`; logs in `~/Library/Logs/TaskTrace`.
- Before an upgrade changes the database structure, the whole database is backed up to `backups/`. Clean up old backups under Settings → "Storage".
- Other tools' session records are only read, never modified.

</details>

<details>
<summary><b>How do I uninstall it?</b></summary>

Under Settings → "Storage" → "Uninstall Task Trace…", remove the hooks from every tool, optionally deleting the local data too; the app then moves itself to the Trash.

Deleting the app directly leaves the hooks in each tool's config: they stay there and let everything through.

</details>

## Development

```sh
sh scripts/build-desktop.sh                          # builds .runtime/desktop/Task Trace.app
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh                      # Swift client tests
```

- Layout: `plugins/task-trace/` is the Python service and hooks, `desktop/` the macOS app (Swift), `cross/` the unreleased Windows / Linux version ([notes](docs/cross-platform.md)).
- Releasing: pushing a `v*` tag builds and publishes the packages through GitHub Actions; then `sh scripts/publish-cask.sh <tag>` updates the [Homebrew tap](https://github.com/realjru/homebrew-tap).
- More documentation (Chinese): [app and service](docs/desktop.md), [integration notes](docs/harnesses.md), [summary contract](docs/summary-contract.md), [event protocol](docs/event-protocol.md).

## License

[MIT](LICENSE)
