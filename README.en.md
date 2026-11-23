<div align="center">

<img src="docs/images/icon.png" width="112" alt="hhhh icon">

# hhhh

**H**ooks-based **H**uman **H**arness **H**UD

**Running several AI coding tasks at once? Switch back to any of them and know where it stands in seconds.**

<a href="https://github.com/realjru/task-trace/releases/latest"><img src="https://img.shields.io/github/v/release/realjru/task-trace?style=flat-square&label=download" alt="Download the latest release"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-111111?style=flat-square&logo=apple" alt="macOS 14+">
<img src="https://img.shields.io/badge/AI%20tools-15-6f42c1?style=flat-square" alt="Works with 15 AI tools">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT license"></a>

[Why](#why) · [Install](#install) · [The card](#switching-back-to-a-task) · [How it works](#how-it-works) · [Your data](#you-have-the-last-word) · [Supported tools](#supported-ai-tools) · [Connecting another tool](#connecting-another-tool) · [FAQ](#faq) · [中文](README.md)

<img src="docs/images/hhhh-en.png" width="420" alt="hhhh window: both pinned tasks are open: one shows only its goal, status and next step, the other also a path with a pivot; below, the other tasks in flight are grouped by tool, each with its status">

<sub>Demo data: six tasks in flight across four AI tools: building software, making slides, writing a script, asking a question, installing something. Of the two pinned ones, one is two turns old and its card is three lines; the other has run for over three weeks, has a path, and is waiting for your decision.</sub>

</div>

## Why

With AI doing the coding, it's normal to have several things going at once: one session fixing a bug, another refactoring a different project, a third cleaning up docs. While one AI works you look at another, and when you switch back you first have to rebuild that task's context:

- What was this for?
- How far did it get, and was that verified?
- What did we decide, and what changed since?
- Is it waiting on me, or still running?

The answers are buried in long chat logs, and you dig through them on every switch. The more tasks you run at once, the more time goes into remembering.

**hhhh puts the answers on one card per session, and all the cards in one small window docked at the edge of your screen.** The name is four initials:

| | |
| --- | --- |
| **H**ooks-based | It plugs into the hooks each AI tool already has. It changes nothing in the tools and starts no model of its own |
| **H**uman **H**arness | The AI has its harness; this one is for the person, to keep several AI sessions in hand at once |
| **H**UD | A heads-up display: you see where each session stands without switching into it |

The AI working in that session keeps the card up to date, so you don't take notes. hhhh itself never starts a model, never goes online, and keeps everything on your Mac.

## Install

> [!NOTE]
> Requires macOS 14 or later (Apple silicon or Intel) and Python 3.9+. Apple's Command Line Tools (`xcode-select --install`) or a Homebrew Python provide it; the app tells you if it's missing.

**Homebrew**

```sh
brew trust --cask realjru/tap/hhhh    # Homebrew 7+ requires trusting casks from third-party taps; skip on older versions
brew install --cask realjru/tap/hhhh
```

**Or download** `hhhh-<version>.dmg` from [Releases](https://github.com/realjru/task-trace/releases/latest) and drag hhhh into Applications.

<details>
<summary>macOS says it can't verify the developer</summary>

- **macOS 15 and later**: open the app once and click "Done" on the warning. Then open System Settings → Privacy & Security, find hhhh near the bottom, click "Open Anyway" and enter your password. The button only appears for about an hour after you try to open the app.
- **macOS 14**: right-click hhhh in Applications → Open → Open.
- Or in Terminal: `xattr -dr com.apple.quarantine "/Applications/hhhh.app"`

After that it opens normally.

</details>

<details>
<summary>Build from source</summary>

Needs Apple's Command Line Tools (for the Swift compiler); nothing else is downloaded:

```sh
git clone https://github.com/realjru/task-trace.git && cd task-trace
sh scripts/install-desktop.sh
open "$HOME/Applications/hhhh.app"
```

It installs to `~/Applications/hhhh.app` and backs up the previous version first.

</details>

### First run

1. Open hhhh and choose a language.
2. It lists the AI tools it found and the config file it will change for each. Confirm to install the hooks: every file is backed up first, and only hhhh's own entries are added.
3. In Codex, also run `/hooks` once and trust hhhh; in Trae, turn on Hooks in its settings.
4. **Start a new session** in those tools and it shows up in the list.

Show or hide the window from the menu bar icon or with <kbd>Control</kbd> + <kbd>Option</kbd> + <kbd>T</kbd>. The pin at the top keeps the window in front. With the edge button next to it turned on, drag the window to the left, right or top screen edge: it docks there and slides away, and comes back when the pointer touches that edge.

## Switching back to a task

**First, see what needs you.** Sessions from every AI tool (Codex, Claude Code, Gemini CLI and 12 more) share one list: pinned tasks on top, the rest grouped by tool, each card tagged with its tool, with search and filters. Each task shows only its most urgent status:

| Status | Meaning |
| --- | --- |
| Needs approval, Needs answer | The AI stopped to have you approve an action or answer a question |
| Your call | The turn ended and the next step is yours to decide |
| Failed | The turn ended with an error |
| Working | The AI is working; with subtasks, their number is shown |
| New reply | The AI replied and you have not looked; the list also says "N new" |

**Then open the card.** It is three lines and a path: "Building hhhh" in the screenshot above. A short session of two or three turns has no path, only the three lines, like "Quarterly review deck":

```text
◎ A floating window that recalls each AI session in seconds
⚑ Card updates and the path work; polishing now
↳ Your call: review the README, then release

●  Design the task card             1 turn · 10/30
●  Connect AI tools                 3 turns · 10/30
⑂  Pivot: Session AI writes cards           11/6
●  Rebuild card updates             3 turns · 11/6
◉  Polish UI and docs               3 turns · 11/16
```

<div align="center">
<img src="docs/images/card-parts-en.png" width="640" alt="The six parts of a card: name, state, goal, status, next step, path">
</div>

| You want to know | Look at |
| --- | --- |
| What is this for? | **Goal**: what the whole project makes |
| How far along is it? | **Status**: which big parts are done and what kind of work is going on |
| What's next, and who is it waiting on? | **Next step**; when it waits on you, the list says "Your call" |
| How did it get here? | **Path**: the task's major stages in order, the last one being where it is now, with a "Pivot" line where the direction changed |

**Dig deeper only when you need to.** Open a stage to see what you said in each of its turns, and open a turn for the full text; right-click the task to resume the original session in Terminal.

<div align="center">
<img src="docs/images/hhhh-path-en.png" width="420" alt="The stage Connect AI tools, opened: the three prompts of that period with their dates">
</div>

### An example: one card over three weeks

"Building hhhh" in the screenshot is the making of this very app, and its card was written step by step like this. You only talk to the AI; the right column is what changed on the card after the AI submitted an update and it passed the checks:

| When | You tell the AI | What changes on the card |
| --- | --- | --- |
| Day 1 | I run several AI sessions at once and forget what each was doing when I switch back. Build a small window with one card per session | A new card. Goal: a floating window that recalls each AI session in seconds. Status: just started; deciding what goes on a task card. Next step: agree on what a card shows, **your call**. Path: Design the task card |
| Day 1 | Only goal, status and next step on the card, nothing else | Status: the card is settled; connecting the AI tools. The path gains the stage "Connect AI tools" |
| Days 3, 5 | Start with Codex and Claude Code; let the window dock to a screen edge | **Nothing.** These are details inside the stage and stay in the conversation |
| Day 8 | A second model re-reading the chats is slow and costly. Have the AI in the session write the card itself | The path gains "**Pivot**: Session AI writes cards" and the new stage "Rebuild card updates" |
| Days 10, 13 | Check what the AI writes; lock whatever I edit by hand | **Nothing** |
| Day 18 | Add a path that shows how the task got to where it is | Status: card updates and the path work; polishing now. The path gains the stage "Polish UI and docs" |
| Day 23 | The pivot icon points the wrong way | **Nothing** |
| Today | Is anything still missing from the README and screenshots? | Next step: your call, review the README, then release. The list says "Your call" |

Ten turns, five card updates, and the goal never changed. More than three weeks later you read three lines, glance at the path, and know why the task exists, how far it is and who it waits on.

## How it works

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

Hooks are extension points built into each AI tool: when a session starts, when you send a message, when it runs a tool and when it finishes a reply, the tool runs an hhhh command. The AI updates the card only when the task's direction, overall progress, next step or stage changes, and sends the whole card each time. Code checks that:

- goal, status and next step are one line each, at most 64 Latin (32 Chinese) characters, not a list;
- there are at most 12 stages of up to 24 Latin (12 Chinese) characters. Pivots are counted apart: it is a pivot only if the work after it heads somewhere else, so a feature choice, a setting or the order of work is not one;
- nothing specific from the turn is named (features, files, numbers, test results): those stay in the conversation;
- the AI cannot change what you locked.

The full rules are in the [summary contract](docs/summary-contract.md) (Chinese) and the [prompt](plugins/task-trace/prompts/trace-summary.md); the multi-turn evaluation with real tools is in the [evaluation notes](docs/trace-evaluation.md) (Chinese).

## You have the last word

**Everything on a card can be edited.** Double-click the name, goal, status, next step or any entry of the path to edit it. Edited text is locked and the AI no longer rewrites it; unlock it any time to hand it back. Right-click an entry of the path to delete it. Each card also has a note only you can write.

**You decide what is kept.** Settings → History chooses which of each turn's text is stored on your Mac:

| Choice | Effect |
| --- | --- |
| Your prompts only (default) | A stage opens to what you said in each turn |
| Prompts and replies | It also shows the AI's final reply in each turn |
| Nothing | A stage cannot be opened; cards are updated as usual |

> [!IMPORTANT]
> **The card is sent to the model your AI tool uses**, as part of the prompt alongside your conversation. Apart from that, hhhh sends nothing anywhere.

**Your data stays on your Mac.**

- Data lives in `~/Library/Application Support/TaskTrace`; logs in `~/Library/Logs/TaskTrace`.
- Unless you chose "Prompts and replies", an event delivered by hooks keeps only its identifiers once processed, not the prompt, the reply or tool calls.
- Other tools' session records are only read, never modified.
- Before an upgrade changes the database structure, the whole database is backed up to `backups/`. Clean up old backups under Settings → "Storage".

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

- **Without hooks**: past Codex, Claude Code and Gemini CLI sessions are listed too (their session records are read, never modified), but with a title only; opened, they say "Card updates are not turned on. Turn them on in Settings". Turn the tool on and its new sessions get cards.
- **A tool that is not in the list**: if it has hooks, you can connect and name it yourself; see [Connecting another tool](#connecting-another-tool).
- **Not supported**: Aider and Zed have no hooks; the hook output of Cline CLI, Windsurf, Augment, Crush, Goose and iFlow CLI never reaches the AI's context; Factory Droid's interactive UI needs a Factory account so it can't be verified, and its scripted mode (`droid exec`) sends no prompt event.

Config file locations and detection details are in the [integration notes](docs/harnesses.md) (Chinese).

## Connecting another tool

A tool that is not in the list can be connected as long as it can run a command at a few moments of a session; you choose its name. In hhhh, Settings → AI tools → "Add another tool…" takes the name and gives you instructions to paste to that tool's own AI, which then sets itself up. Those instructions are this specification.

**1. Run the same command at these moments**, passing the moment's JSON on standard input:

```sh
/usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" \
  --harness <your name for it> --format claude-code --event <event name>
```

| Moment | Event name | Required |
| --- | --- | --- |
| A session starts | `SessionStart` | Yes |
| The user sends a message | `UserPromptSubmit` | Yes |
| The reply for a turn is finished | `Stop` | Yes |
| A shell command is about to run | `PreToolUse` | If the tool has it; sandboxed tools save the card through it |
| The turn failed with an error | `StopFailure` | If the tool has it |
| The session ends | `SessionEnd` | If the tool has it |

**2. Put these fields in the JSON** (common spellings such as `sessionId` or `workdir` are read too):

| Field | On | Content |
| --- | --- | --- |
| `session_id` | every event | The session's unique id |
| `cwd` | every event | The project folder |
| `prompt` | `UserPromptSubmit` | The user's message |
| `last_assistant_message` | `Stop` | The AI's final reply for the turn |
| `tool_name`, `tool_input` | `PreToolUse` | The tool and its arguments |

If the tool's payload lacks some of them, a small wrapper script adds them and then calls the command.

**3. Hand the command's output to the AI.** On `UserPromptSubmit` the command prints:

```json
{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "…"}}
```

`additionalContext` is this session's task card and the rules for keeping it. It has to reach the AI's context, or the AI will not update the card. Convert the format in the wrapper if the tool expects another one. Other events print `{}`.

**4. The command never blocks your tool.** Without Python or hhhh it prints `{}` and exits normally.

**5. A tool with no hooks at all** can instead append one JSON line per event to `~/Library/Application Support/TaskTrace/inbox/<your name for it>/events.jsonl`, with `hook_event_name` set to the event name. Sessions are recorded, but the card cannot reach the AI, so it is not updated automatically.

**Test it**: this should print `{}`. Then start a new session in that tool and send a message; it appears in hhhh's list.

```sh
echo '{"session_id":"hhhh-test","cwd":"'"$PWD"'"}' | /usr/bin/python3 "$HOME/Library/Application Support/TaskTrace/runtime/task-trace/collector.py" --harness <your name for it> --format claude-code --event SessionStart
```

## FAQ

What each setting does is in the [settings reference](docs/settings.en.md).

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

Only when you turn on a tool's switch, and only that tool's config file: it's backed up first, and only hhhh's own entries are added or removed. Other settings and the tool's trust state are left alone.

If Python is missing, hhhh is uninstalled or its service isn't running, the hooks simply let everything through.

</details>

<details>
<summary><b>A session is missing from the list.</b></summary>

Scripted runs (`codex exec`, `claude -p`), sub-agents, sessions in scratch folders and empty sessions are hidden by default (not deleted). Click "N automated, scratch or empty sessions hidden" at the bottom of the list to show them.

</details>

<details>
<summary><b>What are the stages and pivots on the path? How do I get back to the session?</b></summary>

- Stages are the task's major periods of work as the AI names them; a stage is added only when the main activity changes. The blue dot is the current stage; it becomes a check mark when the task is finished. Rework and fixes belong to the stage they happen in.
- A pivot marks where the direction changed. It sits between two stages and covers no turns.
- "N turns · date" on the right is how many turns the stage covers and when it began.
- Double-click to reword an entry (it is then locked and the AI leaves it alone); right-click to delete. Sessions of three turns or fewer show no path.
- Click a stage: each of its turns shows what you said; open one for the full text. Settings → History chooses what is kept: your prompts only (the default), prompts and replies, or nothing; with nothing kept, a stage cannot be opened. "N new" in the list marks a new turn; opening the card marks it read.
- Each card also has a note only you can write (right-click → Add Note).
- Back to the session: right-click → "Resume Session in Terminal", the same for every tool: it opens Terminal in the project folder and runs that tool's own resume command. Available for Codex, Claude Code, Qwen Code, CodeBuddy, Copilot CLI, Junie, OpenCode, Kilo Code and Amp. Gemini CLI resumes by list position only, Cursor, Kiro and Devin sessions may come from their editors, and Trae and Cline have no CLI, so they don't offer it rather than open the wrong session.

</details>

<details>
<summary><b>How do I uninstall it?</b></summary>

Under Settings → "Storage" → "Uninstall hhhh…", remove the hooks from every tool, optionally deleting the local data too; the app then moves itself to the Trash.

Deleting the app directly leaves the hooks in each tool's config: they stay there and let everything through.

</details>

## Development

```sh
sh scripts/build-desktop.sh                          # builds .runtime/desktop/hhhh.app
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
sh scripts/test-swift-client.sh                      # Swift client tests
```

- Layout: `plugins/task-trace/` is the Python service and hooks, `desktop/` the macOS app (Swift), `cross/` the unreleased Windows / Linux version ([notes](docs/cross-platform.md)).
- Releasing: pushing a `v*` tag builds and publishes the packages through GitHub Actions; then `sh scripts/publish-cask.sh <tag>` updates the [Homebrew tap](https://github.com/realjru/homebrew-tap).
- More documentation (Chinese): [app and service](docs/desktop.md), [integration notes](docs/harnesses.md), [summary contract](docs/summary-contract.md), [event protocol](docs/event-protocol.md).

## License

[MIT](LICENSE)
