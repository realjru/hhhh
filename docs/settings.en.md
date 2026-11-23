# Settings

[中文](settings.md)

Click the gear at the top right of the window to open Settings.

| Setting | What it does |
| --- | --- |
| Language | The app's language; cards are written in it too |
| Update task cards | When off, the AI no longer receives cards; sessions are still recorded, and the menu bar icon turns dashed |
| Cards for | All tasks (default), or only pinned tasks |
| Task name | Smart task title (a short name from the AI), or the tool's original session title |
| History | Which of each turn's text is kept: your prompts only (default), prompts and replies, or nothing. Applies to turns from now on |
| Capture | All projects, or only sessions in selected project folders (currently this limits hooks only; past sessions read from disk are not filtered) |
| AI tools | A switch per tool: turning it on detects the tool, then installs hooks; turning it off removes only hhhh's hooks. Also "Detect again" and "Add another tool…" |
| Storage | Where data lives and how big it is, Open folder, Clean up old backups…, Uninstall hhhh… |

## Tags under "AI tools"

| Tag | Meaning |
| --- | --- |
| Installed | The hooks are written and working |
| Needs repair | The hooks are outdated; click "Repair" |
| Not enabled | Written, waiting for the tool's approval, e.g. Codex hasn't trusted them yet |
| Disabled | Turned off by the tool's own settings |
| Not installed | The tool wasn't found on this Mac |

Hover a tag to see why. "Last trace" on the right is when an event last arrived, the plainest sign of whether the hooks are working.
