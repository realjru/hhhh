# Task Trace

[中文](README.md) | English

Pick up where you left off when you jump between AI coding tools, projects and sessions.

Task Trace is a macOS menu bar app. It lists the sessions of every AI coding tool on your Mac as tasks, each with a card that answers three questions: **why, how far along, and what's next**. The card is kept up to date by **the AI already working in that session**. Task Trace never starts a model of its own, never goes online, and keeps everything on your Mac.

- **Every tool in one place**: Codex, Claude Code, Gemini CLI, Qwen Code, OpenCode and 11 more show up once their hooks are installed. Nothing to configure per project.
- **Cards that follow the conversation**: goal, status, next step, decisions still in force, and the path so far. The AI submits one update before each reply, and code checks its format and rules.
- **You have the last word**: double-click anything to edit it. What you change is locked, and the AI no longer rewrites it.

macOS only for now (macOS 14 or later, Apple silicon and Intel).

<p align="center"><img src="docs/images/task-trace-en.png" width="400" alt="Task Trace window: a pinned task expanded with goal, status, next step and path; other sessions grouped by tool below"></p>

<p align="center"><sub>All tasks in the screenshot are demo data</sub></p>

## Features

**Task list**

- Pinned tasks on top, the rest grouped by tool. Search, or filter by project and tool.
- One status tag per task, the most urgent one: Needs approval, Needs answer, Failed, Working (with the number of subtasks), Your call, New reply, Interrupted, Quiet N min, and so on.
- "N new" marks new progress; opening the card marks it read.
- Scripted runs (`codex exec`, `claude -p`), sub-agents, sessions in scratch folders and empty sessions are hidden by default (not deleted); show them from the bottom of the list.

**Task card**

- **Goal / Status / Next step**: the status describes where the whole task stands, not what this turn did. When the next step waits on you, the list shows "Your call".
- **Path**: a timeline like git log. Dot colors mark the kind: orange for decisions, green for milestones, purple for changes of direction, red for problems or rework, gray for ordinary progress, and a hollow blue ring for new progress not yet summarized.
  - Only the latest rows show by default; earlier ones fold into "Show N earlier points", and finished phases collapse into one row.
  - A decision that changed is struck through with "→ Now: …". Same-topic decisions merged into one show "Merged from N"; click to see the originals.
  - Click a point to read what was said in that turn.
- **Agreements**: working agreements (how to test, which tools to use) sit behind "N agreements" at the top right of the path.
- **Note**: yours alone.
- **Back to the session**: Codex sessions open in Codex Desktop, or copy the `codex resume` command; Claude Code sessions resume in Terminal. Tools only offer links to a session, never to a single message.

**Editing and locking**

Double-click the name, goal, status, next step, a path point or a decision to edit it in place. Edited text is locked; hover to see the lock and unlock it to hand it back to the AI. Right-click to copy, delete, or fold the path before a point.

## How it works

1. **Capture**: once you turn on hooks for a tool in Settings, it tells Task Trace when a session starts, when you send a message, when it runs a tool and when it finishes a reply.
2. **Card in**: every time you send a message, the hooks give the current AI this session's task card and the update rules as extra context.
3. **Update out**: before its final reply, the AI runs one command that submits what changed this turn (new decisions, path points, status…).
4. **Checked by code**: an update that breaks the rules is sent back with the reason, and the AI fixes and resubmits it. For example:
   - only choices you adopted, implemented or verified count as decisions, not options still under discussion;
   - a change of mind must reference and replace the old decision, which is kept;
   - when decisions pile up they must be merged by topic, each merged decision in one line;
   - the AI cannot change what you locked.

Worth knowing:

- **The card is sent to the model your AI tool uses**, as part of the prompt alongside your conversation. Task Trace itself sends nothing anywhere.
- **It costs some tokens**: each message carries the card, usually 200–300 tokens and about 1,500 for a large task. The first turn of a new session, and every 25th turn after it, also carries the full rules, a little over 1,000 tokens. The AI also runs one extra command per turn. To keep cards only for the tasks that matter, set "Cards for" to pinned tasks in Settings.
- **Will my tool ask to approve that command every turn?** Claude Code and OpenCode allow it automatically. Turning on hooks for Kilo Code adds a rule to its config that allows exactly this command. Other tools follow their own permission settings and may ask.
- **Hooks never get in the way**: if Python is missing, Task Trace is uninstalled or its service isn't running, the hooks simply let everything through.

The full rules are in the [summary contract](docs/summary-contract.md) and the [prompt](plugins/task-trace/prompts/trace-summary.md); the multi-turn evaluation with real tools is in the [evaluation notes](docs/trace-evaluation.md). These documents are in Chinese; the prompt is in English.

## Supported AI tools

The table lists only tools whose hooks can hand the card to the AI. Each has its own switch under Settings → "AI tools".

| Tool | How it was verified | Notes |
| --- | --- | --- |
| Codex (CLI / Desktop) | Tested: hook capture and multi-turn updates with a real model | Also reads past sessions; after turning it on, run `/hooks` in Codex once to trust it |
| Claude Code | Tested in daily use | Also reads past sessions; the update command is allowed automatically |
| Qwen Code, OpenCode, Kilo Code | A full turn with a real model, in a Linux container | |
| Gemini CLI | Reading past sessions tested; hooks only format-tested | Also reads past sessions |
| Cline | Capture tested | The CLI's hook output never reaches the model, so the AI can't keep the card there; the VS Code extension should work from its source but is untested |
| Factory Droid, CodeBuddy Code | Hooks fire as expected; a full turn needs a login and is untested | |
| Cursor, GitHub Copilot CLI, Devin, Kiro, Trae, JetBrains Junie, Amp | Built from their documentation; only install and removal verified | Trae needs Hooks turned on in its settings; Copilot CLI only receives the card when a session starts |

- **Sessions without hooks**: past Codex, Claude Code and Gemini CLI sessions are listed even without hooks (their session records are read, never modified), but no AI keeps their cards, and the path shows the last 3 turns.
- **A tool not in the list**: if it has hooks, connect it under "Add another tool…". It gives you the collector command, or a set of instructions to paste to that tool's AI so it can set itself up.
- **Not supported**: Aider and Zed have no hooks; the hook output of Windsurf, Augment, Crush, Goose and iFlow CLI never reaches the AI's context.

Config file locations, detection logic and test details are in the [integration notes](docs/harnesses.md) (Chinese).

## Install

The service and hooks need **Python 3.9 or later**. The `/usr/bin/python3` that ships with macOS works once Apple's Command Line Tools are installed (`xcode-select --install`); a Homebrew Python works too. Without Python the app tells you, and the hooks simply let everything through.

### Option 1: download the app (recommended)

1. Download `Task-Trace-<version>.dmg` from [Releases](https://github.com/realjru/task-trace/releases/latest), open it and drag Task Trace into Applications.
2. If macOS says it can't verify the developer the first time you open it:
   - **macOS 15 and later**: open it once and click "Done" on the warning. Then open System Settings → Privacy & Security, find Task Trace near the bottom, click "Open Anyway" and enter your password. The button only appears for about an hour after you try to open the app.
   - **macOS 14**: right-click Task Trace in Applications → Open → Open.
   - Or in Terminal: `xattr -dr com.apple.quarantine "/Applications/Task Trace.app"`

After that it opens normally.

### Option 2: Homebrew

```sh
brew install --cask realjru/tap/task-trace
```

The first launch needs the same step as above.

### Option 3: build from source

Needs Apple's Command Line Tools (for the Swift compiler); nothing else is downloaded:

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/Task Trace.app"
```

It installs to `~/Applications/Task Trace.app` and backs up the previous version first.

## First run

1. Choose a language (中文 or English).
2. The app lists the AI tools it found and the config file it will change for each. Confirm to install the hooks; every file is backed up first, and only Task Trace's own entries are added.
3. A few tools need one more step: in Codex, run `/hooks` and trust Task Trace; in Trae, turn on Hooks in its settings.
4. **New sessions** pick it up.

Show or hide the window from the menu bar icon or with **Control–Option–T**. The menu bar also has "Update task cards" (the icon turns dashed while it's off), "Cards for", Keep on Top, Detect AI Tools Again and Open Data Folder.

## Settings

| Setting | What it does |
| --- | --- |
| Language | The app's language; cards are written in it too |
| Update task cards | When off, the AI no longer receives cards; sessions are still recorded |
| Cards for | All tasks (default), or only pinned tasks |
| Task name | Smart task title (a short name from the AI), or the tool's original session title |
| Capture | All projects, or only sessions in selected project folders (currently this limits hooks only; past sessions read from disk are not filtered) |
| AI tools | A switch per tool: turning it on detects the tool, then installs hooks; turning it off removes only Task Trace's hooks (after a confirmation). Also "Detect again" and "Add another tool…" |
| Storage | Where data lives and how big it is, Open folder, Clean up old backups…, Uninstall Task Trace… |

Tags next to each tool under "AI tools": **Installed**; **Needs repair** (the hooks are outdated, click "Repair"); **Not enabled** (written, waiting for the tool's approval, e.g. Codex hasn't trusted them yet); **Disabled** (turned off by the tool's own settings); **Not installed** (the tool wasn't found). Hover a tag to see why and which file was checked. "Last trace" on the right is when an event last arrived, the plainest sign of whether the hooks are working.

## FAQ

**The card never updates.** Check, in order:

1. The tool's tag under Settings → "AI tools": "Needs repair" → click Repair; "Not enabled" → approve as described.
2. Whether "Last trace" is long ago: hooks only apply to sessions **started after** they were installed.
3. Whether "Update task cards" is on, and whether "Cards for" is set to pinned tasks only.

**A session is missing from the list.** It may be hidden as a scripted run, sub-agent or scratch session: click "N automated, scratch or empty sessions hidden" at the bottom of the list to show them.

**Will it change my AI tools' configuration?** Only when you turn on a tool's switch, and only that tool's config file: it's backed up first, and only Task Trace's own entries are added or removed. Other settings and the tool's trust state are left alone.

## Data and privacy

- Data lives in `~/Library/Application Support/TaskTrace`; logs in `~/Library/Logs/TaskTrace`.
- Before an upgrade changes the database structure, the whole database is backed up to `backups/`. Clean up old backups under Settings → "Storage".
- Other tools' session records are only read, never modified.
- Task Trace doesn't go online or start models. The card travels as part of the prompt, through your AI tool, to the model it uses.

## Uninstall

Under Settings → "Storage" → "Uninstall Task Trace…", remove the hooks from every tool, optionally deleting the local data too; the app then moves itself to the Trash.

Deleting the app directly leaves the hooks in each tool's config: they stay there and let everything through.

## Development

```sh
sh scripts/build-desktop.sh                          # builds .runtime/desktop/Task Trace.app
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh                      # Swift client tests
python3 tests/real_harness/run_eval.py --out .runtime/eval/<new folder>   # multi-turn evaluation with real tools; uses model quota
sh scripts/package-release.sh --url-base <release download URL>        # DMG, ZIP and Homebrew cask in dist/
```

- Pushing a `v*` tag builds and publishes the macOS packages through GitHub Actions (`.github/workflows/release.yml`); then `sh scripts/publish-cask.sh <tag>` updates the Homebrew tap ([realjru/homebrew-tap](https://github.com/realjru/homebrew-tap)).
- Layout: `plugins/task-trace/` is the Python service and hooks, `desktop/` the macOS app (Swift), `cross/` the unreleased Windows / Linux version ([notes](docs/cross-platform.md)).
- More documentation (Chinese): [app and service](docs/desktop.md) (structure, file locations, troubleshooting, demo data for screenshots), [integration notes](docs/harnesses.md), [summary contract](docs/summary-contract.md), [event protocol](docs/event-protocol.md).

## License

[MIT](LICENSE)
