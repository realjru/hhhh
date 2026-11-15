"""Preview or install Task Trace hooks into a harness's own configuration.

Shipped inside the app (the desktop "安装实时接入" button) and used by
scripts/configure-harness.py. Only Task Trace definitions are merged; other
settings are preserved, the old file is backed up, host trust is never set.
"""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import stat
import sys
import tempfile
import uuid

PLUGIN = Path(__file__).resolve().parent
from harnesses import canonical_harness, hook_events, payload_format, FORMATS, CLAUDE_COMPATIBLE

MARKER = "Task Trace: 保存本地事件"


def default_config(harness, scope="user", project=None, environ=None, format=None):
    harness = canonical_harness(harness)
    format = payload_format(harness, format)
    environment = os.environ if environ is None else environ
    project = Path(project or Path.cwd()).expanduser().resolve()
    if harness == "kilo":
        if scope != "user":
            raise ValueError("Only the user-level plugin folder is supported for Kilo Code.")
        return Path.home() / ".config/kilo/plugin/task-trace.js"
    if harness == "opencode" and format in ("generic", "opencode"):
        if scope == "local":
            raise ValueError("OpenCode uses --scope user or project.")
        if scope == "project":
            return project / ".opencode/plugins/task-trace.js"
        custom = environment.get("OPENCODE_CONFIG_DIR")
        xdg = environment.get("XDG_CONFIG_HOME")
        base = Path(custom).expanduser() if custom else (Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config") / "opencode"
        return base / "plugins/task-trace.js"
    if format in ("cursor", "gemini"):
        if scope == "local":
            raise ValueError("This harness uses --scope user or project.")
        if scope == "user":
            from mainstream_adapters import default_config_path
            return default_config_path(format)
        return project / (".cursor/hooks.json" if format == "cursor" else ".gemini/settings.json")
    if format == "codex":
        if scope == "local":
            raise ValueError("Codex uses --scope user or project; local is Claude Code only.")
        directory = Path(environment.get("CODEX_HOME") or Path.home() / ".codex") if scope == "user" else project / ".codex"
        return directory.expanduser() / "hooks.json"
    if format != "claude-code":
        raise ValueError("Generic events use the collector command directly; no host config path is assumed.")
    from extra_harnesses import SPECS
    if harness in SPECS:
        if scope != "user":
            raise ValueError("Only the user-level config is supported for this harness.")
        return Path(SPECS[harness]["config"]).expanduser()
    if harness in CLAUDE_COMPATIBLE:
        if scope == "local":
            raise ValueError("This harness uses --scope user or project.")
        user = Path(CLAUDE_COMPATIBLE[harness]).expanduser()
        return user if scope == "user" else project / user.parent.name / user.name
    if scope == "user":
        return Path(environment.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser() / "settings.json"
    return project / ".claude" / ("settings.local.json" if scope == "local" else "settings.json")


def collector_command(harness, collector=None, python=None, format=None):
    harness = canonical_harness(harness)
    format = payload_format(harness, format)
    collector = Path(collector or PLUGIN / "collector.py").resolve()
    # Fail open: if Python or Task Trace's files are gone (data folder deleted, app being updated,
    # developer tools removed), print an empty result and exit 0 — a missing script would make
    # Python exit 2, which hosts treat as "block this prompt / tool call".
    import portable
    if portable.WINDOWS:
        # No /bin/sh on Windows: a small launcher (tasktrace-hook.exe, shipped with the app) does the
        # same checks and always exits 0. It finds Python and the collector itself.
        launcher = os.environ.get("TASK_TRACE_HOOK_LAUNCHER") or str(Path(collector).parent.parent / "tasktrace-hook.exe")
        command = portable.quote([launcher])
    else:
        # /usr/bin/python3 on macOS is only a stub until the Command Line Tools are installed; running
        # the stub opens an install dialog, so there it is used only when xcode-select reports the tools.
        stub_check = ('case "$P" in /usr/bin/*) /usr/bin/xcode-select -p >/dev/null 2>&1 || { echo "{}"; exit 0; } ;; esac; '
                      if portable.MACOS else "")
        guard = ('P=%s; F=%s; %s[ -x "$P" ] && [ -f "$F" ] && exec "$P" "$F" "$@"; echo "{}"'
                 % (shlex.quote(str(python or sys.executable)), shlex.quote(str(collector)), stub_check))
        command = "/bin/sh -c " + shlex.quote(guard) + " task-trace"
    # Keep the existing Codex definition byte-for-byte in its command string.
    if harness != "codex" or format != "codex":
        command += " --harness " + shlex.quote(harness)
    if format != payload_format(harness):
        command += " --format " + shlex.quote(format)
    return command


# Tools whose PreToolUse hook pre-approves exactly the card update command (their shell tool is "Bash"):
# without it they ask on every turn. Claude Code also reports questions to the person.
CHECKPOINT_APPROVAL = {"claude-code": "Bash|AskUserQuestion", "codebuddy": "Bash"}


def definitions(harness, collector=None, python=None, format=None):
    format = payload_format(harness, format)
    command = collector_command(harness, collector, python, format)
    from extra_harnesses import SPECS, definitions as extra_definitions
    if canonical_harness(harness) in SPECS:
        return extra_definitions(canonical_harness(harness), command)
    if format in ("cursor", "gemini"):
        from mainstream_adapters import configuration
        return configuration(format, command)["hooks"]
    events = list(hook_events(harness, format))
    if format == "claude-code":
        # Tool results are read from Claude Code's own transcript, so the
        # per-tool hooks are reduced to the one needed for checkpoints.
        events = [name for name in events if name != "PostToolUse"]
        if harness not in CHECKPOINT_APPROVAL:
            # Their shell tool has another name, and a hook on every tool call costs
            # a process start; checkpoints fall back to the script writing directly.
            events = [name for name in events if name != "PreToolUse"]
    result = {}
    for name in events:
        group = {"hooks": [{"type": "command", "command": command, "timeout": 3, "statusMessage": MARKER}]}
        if format == "claude-code" and name == "PreToolUse":
            group["matcher"] = CHECKPOINT_APPROVAL[harness]
        result[name] = [group]
    return result


FAIL_OPEN = 'echo "{}"'


def is_collector(value):
    """A Task Trace collector path, on its own, inside the fail-open guard, or the Windows launcher."""
    return ((Path(value).name == "collector.py" and Path(value).parent.name == "task-trace")
            or "task-trace/collector.py" in value or "tasktrace-hook" in value)


def _owned(handler, harness):
    if not isinstance(handler, dict) or handler.get("type", "command") != "command":
        return False
    command = handler.get("command") if isinstance(handler.get("command"), str) else handler.get("bash")
    if not isinstance(command, str):
        return False
    try:
        parts = ([command] + handler["args"] if isinstance(handler.get("args"), list)
                 else shlex.split(command))
        if not any(isinstance(value, str) and is_collector(value) for value in parts):
            return False
        selected = parts[parts.index("--harness") + 1] if "--harness" in parts else "codex"
        return canonical_harness(selected) == harness
    except (ValueError, IndexError, TypeError):
        return False


def merge_config(config, harness, desired):
    harness = canonical_harness(harness)
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise ValueError("Existing configuration must contain an object-valued hooks field.")
    merged = deepcopy(config)
    hooks = merged.setdefault("hooks", {})
    for event, replacement in desired.items():
        current = hooks.get(event, [])
        if not isinstance(current, list):
            raise ValueError("Existing event configuration is not an array: " + event)
        owned = []
        for group in current:
            if not isinstance(group, dict) or not (isinstance(group.get("hooks"), list) or isinstance(group.get("command"), str)
                                                   or isinstance(group.get("bash"), str)):
                raise ValueError("Existing hook group cannot be safely merged: " + event)
            owned.extend(handler for handler in group.get("hooks", [group]) if _owned(handler, harness))
        # Preserve an existing, identical definition, including its location
        # among unrelated handlers and any matcher the user chose.
        if owned == replacement[0].get("hooks", replacement):
            continue
        kept = []
        for group in current:
            if "hooks" not in group:
                if not _owned(group, harness):
                    kept.append(group)
                continue
            handlers = [handler for handler in group["hooks"] if not _owned(handler, harness)]
            if handlers:
                preserved = dict(group)
                preserved["hooks"] = handlers
                kept.append(preserved)
            elif not group["hooks"]:
                kept.append(group)
        hooks[event] = kept + deepcopy(replacement)
    return merged


def _replace(destination, old, new, backup_old=True):
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".task-trace-hooks-", dir=str(destination.parent))
    backup = None
    try:
        if old is not None:
            from portable import copy_mode
            copy_mode(fd, destination)
        with os.fdopen(fd, "wb") as output:
            output.write(new)
            output.flush()
            os.fsync(output.fileno())
        if destination.is_symlink() or (destination.read_bytes() if destination.exists() else None) != old:
            raise ValueError("Configuration changed during preparation; retry the preview before applying.")
        if old is not None and backup_old:
            suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:6]
            backup = destination.with_name(destination.name + ".task-trace-backup-" + suffix)
            shutil.copy2(destination, backup)
        os.replace(temporary, destination)
        from portable import fsync_dir
        fsync_dir(destination.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return backup


def configure(destination, harness, apply=False, collector=None, python=None, format=None):
    harness = canonical_harness(harness)
    format = payload_format(harness, format)
    destination = Path(destination).expanduser().absolute()
    if destination.is_symlink():
        raise ValueError("Refusing to replace a symlink; pass the intended real --config path.")
    from extra_harnesses import SPECS
    if SPECS.get(harness, {}).get("shape") in ("list", "scripts"):
        return _configure_whole(destination, harness, collector, python, format, apply)
    old = destination.read_bytes() if destination.exists() else None
    plugin_template = SPECS.get(harness, {}).get("template") or (
        "integrations/opencode-task-trace.js" if harness in ("opencode", "kilo") and format in ("generic", "opencode") else None)
    if plugin_template:
        template = (PLUGIN / plugin_template).read_text(encoding="utf-8")
        if old is not None and b"/* TASK_TRACE_CONFIG */" not in old:
            raise ValueError("Existing plugin file is not a Task Trace plugin; it was left alone.")
        settings = {"python": str(python or sys.executable), "collector": str(Path(collector or PLUGIN / "collector.py").resolve()),
                    "harness": harness}
        content, count = re.subn(r"(const CONFIG = /\* TASK_TRACE_CONFIG \*/ )[^\n]*;", lambda match: match.group(1) + json.dumps(settings, ensure_ascii=False) + ";", template, count=1)
        if count != 1:
            raise ValueError("OpenCode plugin template has no expected configuration marker.")
        new = content.encode("utf-8")
        changed = old != new
        backup = _replace(destination, old, new, backup_old=False) if apply and changed else None
        return {"harness": harness, "format": "generic", "destination": str(destination), "changed": changed,
                "applied": bool(apply), "backup": str(backup) if backup else None, "plugin_config": settings,
                "note": "Installs only this local Task Trace plugin; no other OpenCode config or trust is modified."}
    config = json.loads(old.decode("utf-8")) if old is not None else {}
    desired = definitions(harness, collector, python, format)
    merged = merge_config(config, harness, desired)
    spec = SPECS.get(harness, {})
    for key, value in spec.get("header", {}).items():
        merged.setdefault(key, value)
    if apply and spec.get("manifest"):
        manifest = Path(spec["manifest"][0]).expanduser()
        if not manifest.exists():
            _replace(manifest, None, (json.dumps(spec["manifest"][1], indent=2) + "\n").encode("utf-8"))
    if format == "cursor":
        if merged.get("version", 1) != 1:
            raise ValueError("Unsupported Cursor hooks configuration version; existing file was not changed.")
        merged.setdefault("version", 1)
    changed = merged != config
    backup = None
    if apply and changed:
        backup = _replace(destination, old, (json.dumps(merged, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                          backup_old=not spec.get("own_file"))
    return {"harness": harness, "format": format, "destination": str(destination), "changed": changed,
            "applied": bool(apply), "backup": str(backup) if backup else None,
            "hooks": desired,
            "note": "Only Task Trace definitions are merged. Other settings are preserved; host trust is never modified."}


def remove_config(config, harness):
    """Drop only Task Trace handlers for this harness; everything else stays as it was."""
    harness = canonical_harness(harness)
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise ValueError("Existing configuration must contain an object-valued hooks field.")
    result = deepcopy(config)
    hooks = result.get("hooks", {})
    for event in list(hooks):
        current = hooks[event]
        if not isinstance(current, list):
            continue
        kept = []
        for group in current:
            if not isinstance(group, dict):
                kept.append(group)
            elif "hooks" not in group:
                if not _owned(group, harness):
                    kept.append(group)
            else:
                handlers = [h for h in group["hooks"] if not _owned(h, harness)] if isinstance(group["hooks"], list) else group["hooks"]
                if handlers or not group["hooks"]:
                    kept.append(dict(group, hooks=handlers))
        if kept:
            hooks[event] = kept
        elif current:
            del hooks[event]  # The event only held our handlers.
    if "hooks" in result and not hooks and "hooks" in config and config["hooks"]:
        del result["hooks"]  # Nothing but ours was there.
    return result


def unconfigure(destination, harness, apply=False, format=None):
    """Remove Task Trace hooks for one harness (backup first); the inverse of configure."""
    harness = canonical_harness(harness)
    format = payload_format(harness, format)
    destination = Path(destination).expanduser().absolute()
    if destination.is_symlink():
        raise ValueError("Refusing to replace a symlink.")
    from extra_harnesses import SPECS
    if SPECS.get(harness, {}).get("shape") in ("list", "scripts"):
        return _unconfigure_whole(destination, harness, apply)
    if not destination.exists():
        return {"harness": harness, "destination": str(destination), "changed": False, "applied": bool(apply), "backup": None}
    old = destination.read_bytes()
    if (harness in ("opencode", "kilo") and format in ("generic", "opencode")) or SPECS.get(harness, {}).get("shape") == "plugin":
        if b"/* TASK_TRACE_CONFIG */" not in old:
            raise ValueError("The plugin file is not a Task Trace plugin; it was left alone.")
        if apply:
            destination.unlink()  # The plugin file is entirely Task Trace's.
        return {"harness": harness, "destination": str(destination), "changed": True, "applied": bool(apply), "backup": None}
    config = json.loads(old.decode("utf-8"))
    cleaned = remove_config(config, harness)
    changed = cleaned != config
    backup = None
    from extra_harnesses import SPECS
    spec = SPECS.get(harness, {})
    if spec.get("own_file") and not cleaned.get("hooks"):
        # The whole file is Task Trace's: delete it rather than leave an empty one (or a backup in the tool's folder).
        if apply:
            destination.unlink()
            manifest = Path(spec["manifest"][0]).expanduser() if spec.get("manifest") else None
            if manifest and manifest.exists():
                manifest.unlink()
        return {"harness": harness, "destination": str(destination), "changed": True, "applied": bool(apply), "backup": None}
    if apply and changed:
        backup = _replace(destination, old, (json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"harness": harness, "destination": str(destination), "changed": changed, "applied": bool(apply),
            "backup": str(backup) if backup else None}


def _configure_whole(destination, harness, collector, python, format, apply):
    """Kiro's hook file and Cline's per-event scripts belong entirely to Task Trace."""
    import extra_harnesses
    spec = extra_harnesses.SPECS[harness]
    desired = definitions(harness, collector, python, format)
    changed = False
    if spec["shape"] == "list":
        content = (json.dumps({"version": "v1", "hooks": desired}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        old = destination.read_bytes() if destination.exists() else None
        if old is not None and not extra_harnesses.owns(old.decode("utf-8", "replace"), harness):
            raise ValueError("%s exists and is not a Task Trace file; it was left alone." % destination)
        changed = old != content
        if apply and changed:
            _replace(destination, old, content, backup_old=False)
    else:
        for directory in extra_harnesses.retired_directories(harness):
            for name in spec["events"]:
                old_path = directory / name
                if old_path.is_file() and extra_harnesses.owns(old_path.read_text(errors="replace"), harness):
                    changed = True
                    if apply:
                        old_path.unlink()  # A folder Task Trace no longer supports for this tool.
        for directory in extra_harnesses.directories(harness):
            for name, text in desired.items():
                path = directory / name
                current = path.read_text() if path.exists() else None
                if current is not None and not extra_harnesses.owns(current, harness):
                    raise ValueError("%s already has a hook that is not Task Trace's; it was left alone." % path)
                if current != text:
                    changed = True
                    if apply:
                        # Entirely Task Trace's own script: no backup next to the tool's hooks.
                        _replace(path, current.encode("utf-8") if current is not None else None, text.encode("utf-8"),
                                 backup_old=False)
                        path.chmod(0o755)
                if apply:
                    # Earlier versions did back these up; remove those copies of our own scripts.
                    for stale in directory.glob(name + ".task-trace-backup-*"):
                        if stale.is_file() and extra_harnesses.owns(stale.read_text(errors="replace"), harness):
                            stale.unlink()
                            changed = True
    return {"harness": harness, "destination": str(destination), "changed": changed, "applied": bool(apply), "backup": None}


def _unconfigure_whole(destination, harness, apply):
    import extra_harnesses
    spec = extra_harnesses.SPECS[harness]
    targets = [destination] if spec["shape"] == "list" else [
        directory / name for directory in extra_harnesses.directories(harness) + extra_harnesses.retired_directories(harness)
        for name in spec["events"]]
    removed = []
    for path in targets:
        if path.is_file() and extra_harnesses.owns(path.read_text(errors="replace"), harness):
            removed.append(str(path))
            if apply:
                path.unlink()  # Entirely Task Trace's own file; nothing of the user's is in it.
    return {"harness": harness, "destination": str(destination), "changed": bool(removed), "applied": bool(apply), "backup": None}


def kilo_permission(collector, enable, apply=True, home=None):
    """Let Kilo run Task Trace's own update command without asking each turn.

    Kilo asks before every shell command by default. One allow rule, for exactly the
    checkpoint script with --harness kilo, goes into ~/.config/kilo/kilo.json; Kilo checks
    each part of a compound command separately, so nothing else rides along.
    Removed again when the hooks are turned off. Files with comments are left alone.
    """
    path = Path(home or Path.home()) / ".config/kilo/kilo.json"
    script = Path(collector).with_name("trace_checkpoint.py")
    pattern = "* %s --harness kilo *" % script
    old = path.read_bytes() if path.exists() else None
    try:
        config = json.loads(old.decode("utf-8")) if old else {}
    except ValueError:
        return {"changed": False, "skipped": "kilo.json has comments or is not plain JSON"}
    if not isinstance(config, dict):
        return {"changed": False, "skipped": "kilo.json is not an object"}
    permission = config.get("permission")
    if permission is not None and not isinstance(permission, dict):
        return {"changed": False, "skipped": "permission is not an object"}
    updated = deepcopy(config)
    rules = updated.setdefault("permission", {})
    bash = rules.get("bash")
    if isinstance(bash, str):  # One policy for every command: keep it as the fallback.
        bash = {"*": bash}
    bash = dict(bash or {})
    for key in [k for k in bash if "trace_checkpoint.py --harness kilo" in k]:
        del bash[key]
    if enable:
        bash[pattern] = "allow"
    if bash:
        rules["bash"] = bash
    else:
        rules.pop("bash", None)
    if not rules:
        updated.pop("permission", None)
    if updated == config:
        return {"changed": False}
    if apply:
        _replace(path, old, (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"changed": True, "pattern": pattern}
