"""Tools whose hooks differ from Claude Code's: where their config lives, how a
hook entry is written, and how their stdin maps onto Task Trace's events.

Every entry follows the tool's official documentation or source (see
docs/harnesses.md); none of these tools runs on the machine this was written
on, so the payload examples in the tests come from those documents.

Each hook command carries ``--event <native name>``: several tools send no
event name (or a different field) on stdin, and the installed entry already
knows which event it is.
"""

import json
import os
from pathlib import Path
import subprocess

# shape:
#   "nested"  {"hooks": {Event: [{"hooks": [{"type": "command", "command": …}]}]}}  (Claude Code layout)
#   "flat"    {"hooks": {Event: [{"command": …}]}}
#   "copilot" {"version": 1, "hooks": {event: [{"type": "command", "bash": …, "timeoutSec": n}]}}
#   "list"    {"version": "v1", "hooks": [{"name", "trigger", "action": {"type": "command", "command"}}]}  (Kiro)
#   "scripts" one executable file per event, named after it (Cline)
# own_file: the whole file belongs to Task Trace (created on enable, removed on disable).
SPECS = {
    "trae": {
        "label": "Trae", "config": "~/.trae/hooks.json", "shape": "nested", "header": {"version": 1},
        "timeout": 10, "context_event": "UserPromptSubmit",
        "events": {"SessionStart": "SessionStart", "UserPromptSubmit": "UserPromptSubmit", "PreToolUse": "PreToolUse",
                   "PostToolUse": "PostToolUse", "Stop": "Stop"},
        "env_cwd": ("TRAE_PROJECT_DIR",),
    },
    "junie": {
        "label": "JetBrains Junie", "config": "~/.junie/config.json", "shape": "nested", "timeout": 10,
        "context_event": "UserPromptSubmit",
        "events": {"SessionStart": "SessionStart", "UserPromptSubmit": "UserPromptSubmit", "PreToolUse": "PreToolUse",
                   "Stop": "Stop", "StopFailure": "StopFailure", "SessionEnd": "SessionEnd"},
        "handler_extra": {"SessionEnd": {"timeout": 2}},
        # PreToolUse, Stop and SessionEnd carry no session id: reuse the one the same Junie process sent last.
        "remember_session": True,
        # Its "cwd" is Junie's own folder (~/.junie); the project is in "project_path" (seen with 26.11.1).
        "cwd_fields": ("project_path",),
    },
    "copilot-cli": {
        "label": "GitHub Copilot CLI", "config": "~/.copilot/hooks/task-trace.json", "shape": "copilot", "own_file": True,
        "header": {"version": 1},
        # Since Copilot CLI 1.0.65 the prompt hook's additionalContext reaches the model (verified on 1.0.105).
        "timeout": 10, "context_event": "userPromptSubmitted", "context_shape": "top",
        "events": {"sessionStart": "SessionStart", "userPromptSubmitted": "UserPromptSubmit", "preToolUse": "PreToolUse",
                   "agentStop": "Stop", "sessionEnd": "SessionEnd", "errorOccurred": "StopFailure"},
        # The card update writes to Task Trace's data folder, outside the workspace: Copilot denies it
        # without asking in -p mode and asks every turn otherwise. Allow exactly that command.
        "allow_checkpoint": "copilot",
    },
    "devin": {
        "label": "Devin (CLI / Desktop)", "config": "~/.config/devin/config.json", "shape": "nested", "timeout": 10,
        "context_event": "UserPromptSubmit",
        "events": {"SessionStart": "SessionStart", "UserPromptSubmit": "UserPromptSubmit", "Stop": "Stop", "SessionEnd": "SessionEnd"},
        "env_cwd": ("DEVIN_PROJECT_DIR",),
    },
    "kiro": {
        "label": "Kiro", "config": "~/.kiro/hooks/task-trace.json", "shape": "list", "own_file": True, "timeout": 10,
        "context_event": "UserPromptSubmit", "context_shape": "plain",
        "events": {"SessionStart": "SessionStart", "UserPromptSubmit": "UserPromptSubmit", "Stop": "Stop", "SessionEnd": "SessionEnd"},
    },
    "cline": {
        # The VS Code extension reads ~/Documents/Cline/Hooks. The CLI (~/.cline/hooks) is not supported:
        # it runs hooks but never hands their output to the model (cline/cline#14963).
        "label": "Cline (VS Code)", "config": "~/Documents/Cline/Hooks", "retired_dirs": ("~/.cline/hooks",),
        "shape": "scripts", "context_event": "UserPromptSubmit", "context_shape": "cline",
        "events": {"TaskStart": "SessionStart", "TaskResume": "SessionStart", "UserPromptSubmit": "UserPromptSubmit",
                   "TaskComplete": "Stop", "TaskCancel": "Interrupt", "TaskError": "StopFailure", "SessionShutdown": "SessionEnd"},
    },
    "amp": {
        # Amp has plugins instead of hooks; the plugin sends events already in Task Trace's shape.
        "label": "Amp", "config": "~/.config/amp/plugins/task-trace.ts", "shape": "plugin",
        "template": "integrations/amp-task-trace.ts", "context_event": "UserPromptSubmit", "context_shape": "top",
        "events": {name: name for name in ("SessionStart", "UserPromptSubmit", "Stop", "StopFailure", "Interrupt")},
    },
}

# Where each field may be found, in order. Dotted names reach into objects.
FIELDS = {
    "session_id": ("session_id", "sessionId", "conversation_id", "taskId", "trajectory_id", "thread_id", "sid", "session"),
    "prompt_id": ("prompt_id",),
    "cwd": ("cwd", "working_dir", "workdir", "workingDirectory", "directory", "project_path", "workspace_roots.0",
            "workspaceRoots.0", "tool_info.cwd"),
    "prompt": ("prompt", "user_prompt", "message", "conversation.userPrompt", "tool_info.user_prompt",
               "userPromptSubmit.prompt", "taskStart.taskMetadata.initialTask", "initialPrompt"),
    "last_assistant_message": ("last_assistant_message", "conversation.agentTextResponse", "tool_info.response",
                               "assistant_response", "taskComplete.taskMetadata.result", "turn.outputText", "answer", "reply"),
    "tool_name": ("tool_name", "toolName"),
    "tool_input": ("tool_input", "toolInput", "toolArgs"),
    "tool_response": ("tool_response", "tool_output", "tool_result", "toolResult.textResultForLlm", "toolResult"),
    "transcript_path": ("transcript_path", "transcriptPath", "tool_info.transcript_path"),
    "error": ("error.message", "error", "error_details"),
}


def _get(payload, dotted):
    value = payload
    for part in dotted.split("."):
        if isinstance(value, list) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else None
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def _grandparent():
    """The tool's own process: hooks run as tool → shell → collector."""
    try:
        out = subprocess.run(["/bin/ps", "-o", "ppid=", "-p", str(os.getppid())], capture_output=True, text=True, timeout=1)
        return int(out.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def normalize(harness, native_event, payload, directory, environ=None):
    """Return a Claude Code–shaped event (hook_event_name, session_id, cwd, …) from a tool's stdin."""
    spec = SPECS[harness]
    env = os.environ if environ is None else environ
    if not isinstance(payload, dict):
        raise ValueError("Hook stdin must be one JSON object.")
    native = native_event or payload.get("hook_event_name") or payload.get("event")
    event = spec["events"].get(native)
    if event is None:
        return None  # An event Task Trace does not use (e.g. Claude Code hooks running under Devin).
    result = {"hook_event_name": event}
    for name in spec.get("cwd_fields", ()):
        if _get(payload, name) not in (None, ""):
            result["cwd"] = _get(payload, name)
            break
    for field, candidates in FIELDS.items():
        if field in result:
            continue
        for name in candidates:
            value = _get(payload, name)
            if value not in (None, "", [], {}):
                result[field] = value
                break
    for name in spec.get("env_session", ()):
        if not result.get("session_id") and env.get(name):
            result["session_id"] = env[name]
    for name in spec.get("env_cwd", ()):
        if not result.get("cwd") and env.get(name):
            result["cwd"] = env[name]
    if isinstance(result.get("tool_input"), str):
        try:
            result["tool_input"] = json.loads(result["tool_input"])  # Copilot CLI sends arguments as a JSON string.
        except ValueError:
            pass
    if event == "Stop" and payload.get("agent_stop_cause") == "error":
        result["hook_event_name"] = "StopFailure"
    if event == "Stop" and payload.get("agent_stop_cause") == "interrupted":
        result["hook_event_name"] = "Interrupt"
    if spec.get("remember_session"):
        _remember_session(harness, result, directory)
    if isinstance(payload.get("source"), str):
        result["source"] = payload["source"]
    return result


CANONICAL = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "StopFailure", "SessionEnd")


def normalize_custom(event, payload):
    """A tool added by the person (Settings → Add another tool): its hook passes --event with
    one of Task Trace's event names; common field spellings are understood, the rest kept."""
    if not isinstance(payload, dict):
        raise ValueError("Hook stdin must be one JSON object.")
    result = dict(payload)
    name = event or payload.get("hook_event_name") or payload.get("event")
    if name not in CANONICAL:
        return None
    result["hook_event_name"] = name
    for field, candidates in FIELDS.items():
        if result.get(field) in (None, "", [], {}):
            for candidate in candidates:
                value = _get(payload, candidate)
                if value not in (None, "", [], {}):
                    result[field] = value
                    break
    return result


def _remember_session(harness, result, directory):
    owner = _grandparent()
    if owner is None:
        return
    path = Path(directory) / "hook-context" / ("%s-%d.json" % (harness, owner))
    try:
        if result.get("session_id"):
            path.parent.mkdir(parents=True, exist_ok=True)
            known = json.loads(path.read_text()) if path.exists() else {}
            if known.get("session_id") != result["session_id"] or (result.get("cwd") and known.get("cwd") != result["cwd"]):
                path.write_text(json.dumps({"session_id": result["session_id"], "cwd": result.get("cwd") or known.get("cwd")}))
        elif path.exists():
            known = json.loads(path.read_text())
            result["session_id"] = known.get("session_id")
            result.setdefault("cwd", known.get("cwd"))
        if result["hook_event_name"] == "SessionEnd" and path.exists():
            path.unlink()
    except (OSError, ValueError):
        pass


def config_path(harness):
    return Path(SPECS[harness]["config"]).expanduser()


MARKER = "# Task Trace hook"


def script(command, native):
    """Cline runs an executable named after the event; this one hands stdin to the collector."""
    return "#!/bin/sh\n%s\nexec %s --event %s\n" % (MARKER, command, native)


def definitions(harness, command):
    """The hooks object to merge into the tool's config, one entry per event."""
    spec = SPECS[harness]
    if spec["shape"] == "scripts":
        return {native: script(command, native) for native in spec["events"]}
    if spec["shape"] == "plugin":
        return {}
    if spec["shape"] == "list":
        return [{"name": "task-trace-" + native, "trigger": native, "timeout": spec["timeout"],
                 "action": {"type": "command", "command": command + " --event " + native}} for native in spec["events"]]
    result = {}
    for native in spec["events"]:
        if spec["shape"] == "copilot":
            result[native] = [{"type": "command", "bash": command + " --event " + native, "timeoutSec": spec["timeout"]}]
            continue
        handler = {"command": command + " --event " + native}
        if spec["timeout"]:
            handler["timeout"] = spec["timeout"]
        handler.update(spec.get("handler_extra", {}).get(native, {}))
        if spec["shape"] == "flat":
            entry = dict(handler, name="task-trace")
        else:
            entry = {"hooks": [dict({"type": "command"}, **handler)]}
            entry.update(spec.get("group_extra", {}).get(native, {}))
        result[native] = [entry]
    return result


def context_reply(harness, native_event, context):
    """Hook output that adds the task card to the model's context, where the tool allows it.

    Returns a dict to print as JSON, or a string for tools that take plain stdout.
    """
    spec = SPECS[harness]
    if not context or spec.get("context_event") != native_event:
        return {}
    shape = spec.get("context_shape")
    if shape == "plain":
        return context
    if shape == "top":
        return {"additionalContext": context}
    if shape == "cline":
        return {"cancel": False, "contextModification": context, "errorMessage": ""}
    return {"hookSpecificOutput": {"hookEventName": native_event, "additionalContext": context}}


def permission_reply(harness, payload):
    """Pre-approve exactly Task Trace's own card update command, in the tool's format; nothing else."""
    shape = SPECS[harness].get("allow_checkpoint")
    if not shape or payload.get("hook_event_name") != "PreToolUse":
        return {}
    from events import checkpoint_command
    found = checkpoint_command(payload)
    if not found or "delta" not in found:
        return {}
    if shape == "copilot":
        return {"permissionDecision": "allow", "permissionDecisionReason": "Task Trace task card update"}
    return {}


def directories(harness):
    spec = SPECS[harness]
    return [Path(spec["config"]).expanduser()] + [Path(d).expanduser() for d in spec.get("extra_dirs", ())]


def retired_directories(harness, home=None):
    """Folders Task Trace once wrote to for this tool and no longer uses."""
    return [Path(d.replace("~", str(home), 1)) if home else Path(d).expanduser() for d in SPECS[harness].get("retired_dirs", ())]


def left_in_retired(harness, home=None):
    """True when Task Trace's own scripts are still in a folder it no longer supports (a repair removes them)."""
    for directory in retired_directories(harness, home):
        for name in SPECS[harness]["events"]:
            try:
                if owns((directory / name).read_text(errors="replace"), harness):
                    return True
            except OSError:
                continue
    return False


def owns(text, harness):
    return "collector.py" in text and ("--harness " + harness) in text


def state(harness):
    """'installed' / 'not_installed' for shapes Task Trace writes as whole files."""
    spec = SPECS[harness]
    if spec["shape"] == "scripts":
        if left_in_retired(harness):
            return "outdated"
        first = Path(spec["config"]).expanduser() / next(iter(spec["events"]))
        try:
            return "installed" if owns(first.read_text(), harness) else "not_installed"
        except OSError:
            return "not_installed"
    try:
        return "installed" if owns(config_path(harness).read_text(), harness) else "not_installed"
    except OSError:
        return "not_installed"
