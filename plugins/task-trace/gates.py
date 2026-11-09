"""Whether a tool will actually run hooks that are written into its config.

Each tool has its own switches (a global "disable hooks" setting, a per-hook flag,
an approval it must record first). This reads them from the tool's own files, as
documented by the tool (see docs/harnesses.md for sources). Nothing is guessed:
a tool without such a setting says so, and the "last trace" time is the evidence.

gate(harness, home) -> {"state": "ok" | "disabled" | "pending" | "manual", "reason": str, "checked": str}
  manual: the tool needs a switch we cannot read (Trae); the last trace is the evidence.
  checked: what was looked at, or "" when the tool has no such setting.
"""
import json
from pathlib import Path
import re
import sys

# Claude Code's managed (organization) settings folder on each system.
MANAGED_CLAUDE = Path({"darwin": "/Library/Application Support/ClaudeCode", "win32": "C:/Program Files/ClaudeCode"}.get(sys.platform, "/etc/claude-code"))


def _json(path):
    """A JSON or JSONC file as a dict; {} when missing or unreadable."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        # JSONC: drop // and /* */ comments outside strings, and trailing commas.
        text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
        text = re.sub(r",(\s*[}\]])", r"\1", text)
        try:
            value = json.loads(text)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _ok(checked, note=""):
    return {"state": "ok", "reason": note, "checked": checked}


def _off(reason, checked):
    return {"state": "disabled", "reason": reason, "checked": checked}


def _pending(reason, checked):
    return {"state": "pending", "reason": reason, "checked": checked}


def _claude_code(home):
    user = home / ".claude/settings.json"
    managed = [MANAGED_CLAUDE / "managed-settings.json"] + sorted((MANAGED_CLAUDE / "managed-settings.d").glob("*.json"))
    for path in managed:
        data = _json(path)
        if data.get("allowManagedHooksOnly") is True:
            return _off("managed settings allow only managed hooks (allowManagedHooksOnly)", str(path))
        if data.get("disableAllHooks") is True:
            return _off("managed settings turn all hooks off (disableAllHooks)", str(path))
    if _json(user).get("disableAllHooks") is True:
        return _off("disableAllHooks is on in ~/.claude/settings.json", "~/.claude/settings.json")
    return _ok("~/.claude/settings.json, managed settings",
               "interactive sessions also need the folder trusted once (Claude Code asks)")


def _codex(home, expected_paths=None):
    path = home / ".codex/config.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    # [features] hooks = false (codex_hooks is the old name).
    section = re.search(r"(?ms)^\[features\]\s*$(.*?)(?=^\[|\Z)", text)
    if section and re.search(r"(?m)^\s*(hooks|codex_hooks)\s*=\s*false\b", section.group(1)):
        return _off("hooks are turned off in ~/.codex/config.toml ([features] hooks = false)", "~/.codex/config.toml")
    hooks_file = str(home / ".codex/hooks.json")
    states = re.findall(r'(?ms)^\[hooks\.state\."([^"]+)"\]\s*$(.*?)(?=^\[|\Z)', text)
    ours = [(key, body) for key, body in states if key.startswith(hooks_file + ":")]
    if any(re.search(r"(?m)^\s*enabled\s*=\s*false\b", body) for _, body in ours):
        return _off("a Task Trace hook is switched off in Codex (/hooks)", "~/.codex/config.toml")
    if not any(re.search(r"(?m)^\s*trusted_hash\s*=", body) for _, body in ours):
        return _pending("Codex has not trusted the hooks yet: run /hooks in Codex and trust Task Trace", "~/.codex/config.toml")
    # A recorded hash that no longer matches is reported by Codex itself (see codex_trust).
    return _ok("~/.codex/config.toml, Codex hook trust")


def codex_trust(trust):
    """Codex's own answer (app-server hooks/list), when available."""
    if trust in ("untrusted", "modified", "mixed"):
        return _pending("Codex has not trusted the current hooks (they changed or are new): run /hooks in Codex and trust Task Trace",
                        "Codex hooks/list")
    if trust == "disabled":
        return _off("the hooks are switched off in Codex (/hooks)", "Codex hooks/list")
    return None


def _gemini(home, command_hint="collector.py"):
    data = _json(home / ".gemini/settings.json")
    config = data.get("hooksConfig") if isinstance(data.get("hooksConfig"), dict) else {}
    if config.get("enabled") is False:
        return _off("hooks are turned off in ~/.gemini/settings.json (hooksConfig.enabled)", "~/.gemini/settings.json")
    disabled = config.get("disabled") if isinstance(config.get("disabled"), list) else []
    if any(isinstance(name, str) and command_hint in name for name in disabled):
        return _off("the Task Trace hook is listed in hooksConfig.disabled", "~/.gemini/settings.json")
    return _ok("~/.gemini/settings.json", "folders Gemini CLI does not trust skip all hooks")


def _factory(home):
    for name in ("settings.json", "settings.local.json", "hooks.json"):
        data = _json(home / ".factory" / name)
        if data.get("hooksDisabled") is True:
            return _off("hooks are turned off in ~/.factory/%s (hooksDisabled)" % name, "~/.factory/" + name)
        if data.get("allowManagedHooksOnly") is True:
            return _off("only managed hooks are allowed (allowManagedHooksOnly in ~/.factory/%s)" % name, "~/.factory/" + name)
    return _ok("~/.factory/settings.json, settings.local.json, hooks.json")


def _opencode(home):
    checked = "~/.config/opencode/opencode.json(c)"
    for name in ("opencode.json", "opencode.jsonc"):
        data = _json(home / ".config/opencode" / name)
        entries = [e for key in ("plugin", "plugins") for e in (data.get(key) or []) if isinstance(e, str)]
        state = True
        for entry in entries:  # Later entries win.
            target, add = (entry[1:], False) if entry.startswith("-") else (entry, True)
            if target in ("*", "task-trace") or (target.endswith(".*") and "task-trace".startswith(target[:-2])):
                state = add
        if not state:
            return _off("the plugin is switched off in ~/.config/opencode/%s" % name, checked)
    return _ok(checked)


def _disable_all(home, folder, files=("settings.json", "settings.local.json")):
    """Claude Code–style "disableAllHooks" / "allowManagedHooksOnly" in a tool's settings."""
    for name in files:
        data = _json(home / folder / name)
        if data.get("disableAllHooks") is True:
            return _off("disableAllHooks is on in ~/%s/%s" % (folder, name), "~/%s/%s" % (folder, name))
        if data.get("allowManagedHooksOnly") is True:
            return _off("only managed hooks are allowed (allowManagedHooksOnly in ~/%s/%s)" % (folder, name), "~/%s/%s" % (folder, name))
    return _ok(", ".join("~/%s/%s" % (folder, name) for name in files))


def _copilot(home):
    import os
    base = Path(os.environ.get("COPILOT_HOME") or home / ".copilot")
    if _json(base / "hooks/task-trace.json").get("disableAllHooks") is True:
        return _off("disableAllHooks is on in the Task Trace hooks file", str(base / "hooks/task-trace.json"))
    if _json(base / "settings.json").get("disableAllHooks") is True:
        return _off("disableAllHooks is on in ~/.copilot/settings.json (GitHub documents it as turning user hooks off)",
                    "~/.copilot/settings.json")
    return _ok("~/.copilot/hooks/task-trace.json, ~/.copilot/settings.json")


def _cline(home):
    # The VS Code extension keeps its "Enable hooks" switch here; the CLI has no such switch.
    if _json(home / ".cline/data/globalState.json").get("hooksEnabled") is False:
        return _off("hooks are turned off in Cline's settings (Enable Hooks)", "~/.cline/data/globalState.json")
    return _ok("~/.cline/data/globalState.json")


def _kiro(home):
    hooks = _json(home / ".kiro/hooks/task-trace.json").get("hooks") or []
    if any(isinstance(h, dict) and h.get("enabled") is False for h in hooks):
        return _off("a Task Trace hook is switched off in Kiro", "~/.kiro/hooks/task-trace.json")
    return _ok("~/.kiro/hooks/task-trace.json")


def _trae(home):
    # Off by default; the person enables hooks in Trae's settings, stored where we cannot read.
    return {"state": "manual", "reason": "Trae runs hooks only after you enable them in Settings → Hooks; Task Trace cannot read that switch",
            "checked": ""}


def _none(note=""):
    """The tool has no setting that turns hooks off or must approve them."""
    return {"state": "ok", "reason": note, "checked": ""}


CHECKS = {
    "claude-code": _claude_code,
    "codex": _codex,
    "gemini-cli": _gemini,
    "factory-droid": _factory,
    "opencode": _opencode,
    "qwen-code": lambda home: _disable_all(home, ".qwen", ("settings.json",)),
    "codebuddy": lambda home: _disable_all(home, ".codebuddy"),
    "copilot-cli": _copilot,
    "cline": _cline,
    "kiro": _kiro,
    "trae": _trae,
    "cursor": lambda home: _none(),
    "devin": lambda home: _none(),
    "junie": lambda home: _none("hooks are an Early Access feature of the Junie CLI"),
    "amp": lambda home: _none("only the PLUGINS=off environment variable turns plugins off"),
    "kilo": lambda home: _none("only the KILO_PURE=1 environment variable skips plugins"),
}


def gate(harness, home):
    check = CHECKS.get(harness)
    if check is None:
        return _none()
    try:
        return check(Path(home))
    except OSError:
        return _none()
