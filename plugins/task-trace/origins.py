"""Where a session came from: a person's work, or automation that only looks like it.

Shared by live hooks and the session-file importer. Only "interactive"
sessions are listed as tasks by default; every other origin is still stored
and can be shown on request.
"""
import json
import os
from pathlib import Path

# Evaluation only: real headless runs (claude -p, codex exec) stand in for a
# person's interactive session. Never set in normal use.
SCRIPTED_AS_INTERACTIVE = "TASK_TRACE_SCRIPTED_AS_INTERACTIVE"

# Codex clients a person drives directly. Others (exec runs, third-party apps
# embedding Codex such as orchestrators) are automation.
INTERACTIVE_CODEX = {"codex desktop", "codex_cli_rs", "codex-tui", "codex_tui", "codex_vscode", "codex-vscode", "codex_ide"}
TEMP_ROOTS = ("/private/tmp/", "/tmp/", "/private/var/folders/", "/var/folders/")


# macOS's fixed system symlinks, applied by string so paths compare the same
# way as before without resolving (which touches protected folders).
# macOS only: /tmp, /var and /etc are links into /private.
_SYSTEM_LINKS = ((("/tmp", "/private/tmp"), ("/var", "/private/var"), ("/etc", "/private/etc"))
                 if __import__("sys").platform == "darwin" else ())


def normalize_path(value):
    path = os.path.normpath(os.path.expanduser(value))
    for link, real in _SYSTEM_LINKS:
        if path == link or path.startswith(link + "/"):
            return real + path[len(link):]
    return path


def path_origin(cwd, data_dir=None):
    """Throwaway directories and Task Trace's own work directory are not tasks."""
    if not isinstance(cwd, str) or not cwd:
        return None
    path = cwd.rstrip("/") + "/"
    if data_dir and path.startswith(str(Path(data_dir).expanduser().resolve()).rstrip("/") + "/"):
        return "internal"
    if any(path.startswith(root) for root in TEMP_ROOTS):
        return "scratch"
    return None


def codex_origin(meta):
    """Classify a Codex session from its rollout session_meta payload."""
    if not isinstance(meta, dict):
        return None
    source = meta.get("source")
    thread_source = meta.get("thread_source")
    if (isinstance(source, dict) and "subagent" in source) or thread_source in ("subagent", "guardian_review"):
        return "subagent"
    originator = str(meta.get("originator") or "").strip().lower()
    if source == "exec" or originator == "codex_exec":
        return "interactive" if os.environ.get(SCRIPTED_AS_INTERACTIVE) == "1" else "exec"
    if thread_source == "agent_created_thread":
        return "automated"
    if originator and originator not in INTERACTIVE_CODEX:
        return "automated"
    return "interactive"


def claude_origin(entrypoint):
    """Claude Code records how it was started; SDK / -p runs are scripted."""
    if not isinstance(entrypoint, str) or not entrypoint:
        return None
    if entrypoint.startswith("sdk") or entrypoint in ("headless", "print"):
        return "interactive" if os.environ.get(SCRIPTED_AS_INTERACTIVE) == "1" else "exec"
    return "interactive"


def transcript_origin(harness, transcript_path):
    """Read only session metadata at the top of a transcript (never content)."""
    if not transcript_path or not str(transcript_path).endswith(".jsonl"):
        return None
    try:
        with open(transcript_path, "r", encoding="utf-8") as handle:
            for _ in range(40):
                line = handle.readline(1024 * 1024)
                if not line:
                    break
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if harness == "codex" and record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
                    return codex_origin(record["payload"])
                if harness == "claude-code" and record.get("entrypoint"):
                    return claude_origin(record["entrypoint"])
    except OSError:
        return None
    return None
