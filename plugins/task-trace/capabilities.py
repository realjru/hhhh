"""What Task Trace can actually do with each harness on this Mac.

Every value here is observed (files, configuration, installed apps) or a
documented fact about the integration; nothing is claimed from a name alone.
``verified`` records how the integration was validated by this project:
"real" = exercised against the real harness / real local data, "fixtures" =
only against recorded payload formats, "none" = not available.
"""
import json
import os
from pathlib import Path
import shlex
import shutil

import gates

HARNESSES = {
    "codex": {"label": "Codex", "history": "~/.codex/sessions", "hooks": "~/.codex/hooks.json",
              "session_ai": True, "jump": "session", "verified": "real"},
    "claude-code": {"label": "Claude Code", "history": "~/.claude/projects", "hooks": "~/.claude/settings.json",
                    "session_ai": True, "jump": "session", "verified": "real"},
    "gemini-cli": {"label": "Gemini CLI", "history": "~/.gemini/tmp", "hooks": "~/.gemini/settings.json",
                   "session_ai": True, "jump": "none", "verified": "fixtures"},
    "cursor": {"label": "Cursor", "history": None, "hooks": "~/.cursor/hooks.json",
               "session_ai": True, "jump": "none", "verified": "fixtures"},
    "opencode": {"label": "OpenCode", "history": None, "hooks": "~/.config/opencode/plugins/task-trace.js",
                 "session_ai": True, "jump": "none", "verified": "fixtures"},
    # Claude Code–compatible hooks.
    "qwen-code": {"label": "Qwen Code", "history": None, "hooks": "~/.qwen/settings.json",
                  "session_ai": True, "jump": "none", "verified": "docs"},
    "codebuddy": {"label": "CodeBuddy Code", "history": None, "hooks": "~/.codebuddy/settings.json",
                  "session_ai": True, "jump": "none", "verified": "docs"},
    # Have hooks or plugins in another format; listed when found, not connected yet.
    "copilot-cli": {"label": "GitHub Copilot CLI", "history": None, "hooks": "~/.copilot/hooks/task-trace.json", "session_ai": True, "jump": "none", "verified": "docs"},
    "devin": {"label": "Devin (CLI / Desktop)", "history": None, "hooks": "~/.config/devin/config.json", "session_ai": True, "jump": "none", "verified": "docs"},
    # The VS Code extension only: the CLI runs hooks but never hands their output to the model.
    "cline": {"label": "Cline (VS Code)", "history": None, "hooks": "~/Documents/Cline/Hooks", "session_ai": True, "jump": "none", "verified": "docs"},
    "kiro": {"label": "Kiro", "history": None, "hooks": "~/.kiro/hooks/task-trace.json", "session_ai": True, "jump": "none", "verified": "docs"},
    # Own hook formats, converted by extra_harnesses; per their documentation, not run on this Mac.
    "trae": {"label": "Trae", "history": None, "hooks": "~/.trae/hooks.json", "session_ai": True, "jump": "none", "verified": "docs"},
    "junie": {"label": "JetBrains Junie", "history": None, "hooks": "~/.junie/config.json", "session_ai": True, "jump": "none", "verified": "docs"},
    "amp": {"label": "Amp", "history": None, "hooks": "~/.config/amp/plugins/task-trace.ts", "session_ai": True, "jump": "none", "verified": "docs"},
    "kilo": {"label": "Kilo Code", "history": None, "hooks": "~/.config/kilo/plugin/task-trace.js", "session_ai": True, "jump": "none", "verified": "docs"},
}
from harnesses import RETIRED  # noqa: E402  (tools no longer supported; hooks removed on uninstall)

SUPPORTED_ONLY_WHEN_FOUND = {k for k, v in HARNESSES.items() if not v["hooks"] and not v["history"]}


def _owned_command(command, harness):
    try:
        parts = shlex.split(command)
    except ValueError:
        return False
    from harness_config import is_collector
    if not any(is_collector(part) for part in parts):
        return False
    selected = parts[parts.index("--harness") + 1] if "--harness" in parts else "codex"
    return {"claude": "claude-code", "gemini": "gemini-cli"}.get(selected, selected) == harness


def hook_state(harness, home=None, expected=None):
    """'installed' when the host config routes events to our collector, else 'not_installed'."""
    home = Path(home or Path.home())
    spec = HARNESSES.get(harness, {})
    if not spec.get("hooks"):
        return "unsupported"
    path = Path(spec["hooks"].replace("~", str(home), 1))
    if harness == "codex" and os.environ.get("CODEX_HOME"):
        path = Path(os.environ["CODEX_HOME"]) / "hooks.json"
    if harness == "claude-code" and os.environ.get("CLAUDE_CONFIG_DIR"):
        path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "settings.json"
    if harness == "opencode":  # Same lookup as harness_config.default_config, which is where it gets installed.
        custom, xdg = os.environ.get("OPENCODE_CONFIG_DIR"), os.environ.get("XDG_CONFIG_HOME")
        if custom:
            path = Path(custom).expanduser() / "plugins/task-trace.js"
        elif xdg and Path(xdg).is_absolute():
            path = Path(xdg) / "opencode/plugins/task-trace.js"
    import extra_harnesses
    if extra_harnesses.SPECS.get(harness, {}).get("shape") in ("list", "scripts"):
        return extra_harnesses.state(harness) if home is None else _whole_state(harness, home)
    if not path.is_file():
        return "not_installed"
    if harness in ("opencode", "kilo") or extra_harnesses.SPECS.get(harness, {}).get("shape") == "plugin":
        return "installed" if "TASK_TRACE_CONFIG" in path.read_text(errors="replace") else "not_installed"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown"
    hooks = config.get("hooks") if isinstance(config, dict) else None
    if not isinstance(hooks, dict):
        return "not_installed"
    found = None
    owned_events = set()
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            for handler in (group.get("hooks", [group]) if isinstance(group, dict) else []):
                command = handler.get("command") or handler.get("bash") if isinstance(handler, dict) else None
                if isinstance(command, str) and _owned_command(command, harness):
                    # Still working, but tied to an app or source location that may move.
                    if "tasktrace-hook" in command:
                        found = "installed"  # The Windows launcher: always fails open, finds the collector itself.
                        continue
                    if expected and str(expected) not in command:
                        return "outdated"
                    from harness_config import FAIL_OPEN
                    if FAIL_OPEN not in command:
                        return "outdated"  # Written before hooks failed open; a repair makes them safe.
                    if harness == "claude-code" and event == "PreToolUse" and "AskUserQuestion" not in str(group.get("matcher", "")):
                        return "outdated"  # Written before questions were watched; a repair adds them.
                    found = "installed"
                    owned_events.add(event)
    try:
        from harness_config import definitions
        wanted = set(definitions(harness))
    except Exception:
        wanted = set()
    if found == "installed" and wanted - owned_events:
        return "outdated"  # Written before Task Trace listened to all of these events; a repair adds them.
    return found or "not_installed"


def _whole_state(harness, home):
    import extra_harnesses
    spec = extra_harnesses.SPECS[harness]
    path = Path(spec["config"].replace("~", str(home), 1))
    if spec["shape"] == "scripts":
        if extra_harnesses.left_in_retired(harness, home):
            return "outdated"  # Scripts left in a folder no longer supported (Cline's CLI); a repair removes them.
        path = path / next(iter(spec["events"]))
    try:
        return "installed" if extra_harnesses.owns(path.read_text(), harness) else "not_installed"
    except OSError:
        return "not_installed"


def _config_path(harness, spec, home):
    """The file a switch in Settings would change, as the user knows it (~/…)."""
    if not spec.get("hooks"):
        return None
    try:
        from harness_config import default_config
        path = Path(default_config(harness))
    except (ValueError, ImportError):
        path = Path(spec["hooks"].replace("~", str(home), 1))
    text = str(path)
    return "~" + text[len(str(Path.home())):] if text.startswith(str(Path.home())) else text


def detect(importer_status=None, codex_hooks=None, home=None, expected=None):
    """One record per harness that is present on this Mac or already has data."""
    home = Path(home or Path.home())
    importer_status = importer_status or {}
    binaries = {"codex": "codex", "claude-code": "claude", "gemini-cli": "gemini", "cursor": "cursor-agent", "opencode": "opencode",
                "qwen-code": "qwen", "codebuddy": "codebuddy",
                "copilot-cli": "copilot", "kiro": "kiro-cli", "junie": "junie", "amp": "amp",
                "kilo": "kilo", "devin": "devin"}
    apps = {"codex": ["/Applications/ChatGPT.app", "/Applications/Codex.app"], "claude-code": ["/Applications/Claude.app"],
            "cursor": ["/Applications/Cursor.app"],
            "devin": ["/Applications/Devin.app"], "kiro": ["/Applications/Kiro.app"],
            "trae": ["/Applications/Trae.app", "/Applications/Trae CN.app"]}
    # Config folders a tool creates on first run (none of them is created by Task Trace).
    folders = {"qwen-code": "~/.qwen", "codebuddy": "~/.codebuddy",
               "devin": "~/.config/devin", "kiro": "~/.kiro", "trae": "~/.trae",
               "junie": "~/.junie", "amp": "~/.config/amp", "kilo": "~/.config/kilo",}
    result = []
    for harness, spec in HARNESSES.items():
        imported = importer_status.get(harness, {})
        history = spec["history"] and Path(spec["history"].replace("~", str(home), 1)).exists()
        present = bool(history or (binaries.get(harness) and shutil.which(binaries[harness]))
                       or any(Path(app).exists() for app in apps.get(harness, []))
                       or (harness in folders and Path(folders[harness].replace("~", str(home), 1)).is_dir()))
        if harness == "cline":
            # The extension, in VS Code or an editor built on it.
            present = any(any((home / editor / "extensions").glob("saoudrizwan.claude-dev-*"))
                          for editor in (".vscode", ".vscode-oss", ".cursor", ".windsurf") if (home / editor / "extensions").is_dir())
        if harness in SUPPORTED_ONLY_WHEN_FOUND and not present:
            continue  # Not connectable yet: only worth a line when it is on this Mac.
        hooks = hook_state(harness, home, expected)
        # Written into the config is not the same as running: read the tool's own switches.
        gate = gates.gate(harness, home)
        if harness == "codex" and codex_hooks:
            gate = gates.codex_trust(codex_hooks.get("trust")) or gate  # Codex's own answer is exact.
        if hooks == "installed" and gate["state"] == "disabled":
            hooks = "disabled"
        elif hooks == "installed" and gate["state"] == "pending":
            hooks = "untrusted"
        elif hooks == "installed" and gate["state"] == "manual":
            hooks = "manual"
        result.append({
            "id": harness, "label": spec["label"], "detected": present,
            "history": "imported" if imported.get("detected") else ("not_found" if spec["history"] else "unsupported"),
            "history_files": imported.get("files", 0), "history_pending": imported.get("pending", 0),
            "history_error": imported.get("error"),
            "live_hooks": hooks,
            "hooks_supported": bool(spec.get("hooks")),
            "gate_reason": gate["reason"], "gate_checked": gate["checked"],
            "config_path": _config_path(harness, spec, home),
            "session_ai": spec["session_ai"] and hooks in ("installed", "outdated", "manual"),
            "jump": spec["jump"], "verified": spec["verified"],
        })
    for harness, imported in importer_status.items():
        if harness in HARNESSES or not imported.get("detected"):
            continue
        # A custom agent writing to the Task Trace inbox.
        result.append({"id": harness, "label": harness, "detected": True, "history": "imported",
                       "history_files": imported.get("files", 0), "history_pending": imported.get("pending", 0),
                       "history_error": imported.get("error"), "live_hooks": "inbox", "session_ai": False,
                       "jump": "none", "verified": "custom"})
    return result


def _in_folder(cwd, command):
    """A resume command for the host's shell, run in the session's folder."""
    import portable
    line = portable.quote(command)
    if not cwd:
        return line
    return ("cd /d %s && " if portable.WINDOWS else "cd %s && ") % portable.quote([cwd]) + line


# How to reopen a session by its id, the same way for every tool: in a terminal, in the session's folder.
# Only tools whose hooks come from the same program that can resume the session (checked with each CLI's
# --help, 2026-11-15). Gemini CLI resumes by list position, not id; Cursor, Kiro and Devin share their hooks
# with an editor whose sessions the CLI cannot open; Trae and Cline have no CLI.
RESUME = {
    "codex": ["codex", "resume", "{id}"],
    "claude-code": ["claude", "--resume", "{id}"],
    "qwen-code": ["qwen", "--resume", "{id}"],
    "codebuddy": ["codebuddy", "--resume", "{id}"],
    "copilot-cli": ["copilot", "--resume={id}"],
    "junie": ["junie", "--resume", "--session-id={id}"],
    "opencode": ["opencode", "--session", "{id}"],
    "kilo": ["kilo", "--session", "{id}"],
    "amp": ["amp", "threads", "continue", "{id}"],
}


def jump_target(harness, session_id, cwd, origin=None, codex_app=None, language=""):
    """Reopen the session in a terminal (session granularity: no host links to a single message), or None."""
    template = RESUME.get(harness)
    if not session_id or not template:
        return None
    program = template[0]
    if harness == "claude-code":
        qlaude = Path.home() / ".qlaude" / "qlaude"  # The person's own Claude Code launcher, when there is one.
        program = str(qlaude) if qlaude.is_file() else program
    if program == template[0] and not shutil.which(program):
        return None
    command = [program] + [part.replace("{id}", session_id) for part in template[1:]]
    label = "Resume Session in Terminal" if language == "en" else "在终端中恢复会话"
    return {"granularity": "session", "label": label, "command": _in_folder(cwd, command)}


