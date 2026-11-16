"""The one exact command shape a session AI uses to submit a checkpoint.

Both the Claude Code auto-approval and the hook-side capture accept only:

    <python> <this plugin>/trace_checkpoint.py [--harness X] [--session X] [--data-dir X] <<'JSON'
    {...one JSON object...}
    JSON

Nothing may precede or follow it: no chaining, pipes, redirections,
substitutions, here-strings or extra lines after the terminator. Anything
else is treated as an ordinary command (normal host permissions, not applied).
"""
import json
from pathlib import Path
import re
import shlex
import sys

SCRIPT = str(Path(__file__).with_name("trace_checkpoint.py"))
FLAGS = ("--harness", "--session", "--data-dir")
# Windows paths (quoted, under Git Bash) carry backslashes.
_SAFE_VALUE = re.compile(r"^[\w./@:+\- %s]{1,512}$" % ("\\\\" if sys.platform == "win32" else ""))
_FORBIDDEN = re.compile(r"[;&|`$<>(){}\\\n\r*?!#~]")


def interpreters():
    names = {sys.executable, "/usr/bin/python3", "/Library/Developer/CommandLineTools/usr/bin/python3",
             "/opt/homebrew/bin/python3", "/usr/local/bin/python3"}
    return names | {str(Path(name).resolve()) for name in names if Path(name).exists()}


def parse(command, data_dir=None):
    """Return the JSON object if ``command`` is exactly a checkpoint, else None.

    The script must be this copy's own, or (given the service's data folder) the runtime copy
    in it: hooks and session AIs run the runtime copy while the service may run from the app.
    """
    if not isinstance(command, str) or "trace_checkpoint.py" not in command:
        return None
    text = command.rstrip("\n")
    head, separator, rest = text.partition(" <<'JSON'\n")
    if not separator or not rest.endswith("\nJSON") and rest != "JSON":
        return None
    body = rest[: -len("JSON")].rstrip("\n") if rest != "JSON" else ""
    if any(line.strip() == "JSON" for line in body.split("\n")):
        return None  # A second terminator would let later lines run as commands.
    # Quoted values are allowed; everything outside quotes must be plain.
    unquoted = re.sub(r"'[^']*'", "''", head)
    if _FORBIDDEN.search(unquoted):
        return None
    try:
        words = shlex.split(head)
    except ValueError:
        return None
    scripts = {SCRIPT}
    if data_dir is not None:
        from runtime import runtime_dir
        scripts.add(str(runtime_dir(data_dir) / "trace_checkpoint.py"))
    if len(words) < 2 or words[0] not in interpreters() or words[1] not in scripts:
        return None
    options = words[2:]
    if len(options) % 2:
        return None
    for flag, value in zip(options[::2], options[1::2]):
        if flag not in FLAGS or not _SAFE_VALUE.match(value):
            return None
    try:
        delta = json.loads(body)
    except ValueError:
        return {"error": "检查点 JSON 无法解析"}
    if not isinstance(delta, dict):
        return {"error": "检查点需要一个 JSON 对象"}
    return {"delta": delta}


if __name__ == "__main__":
    # Used by plugin hosts (OpenCode, Kilo Code) to pre-approve exactly this command:
    # exit 0 only when stdin is a well-formed Task Trace checkpoint and nothing else.
    found = parse(sys.stdin.read())
    sys.exit(0 if found and "delta" in found else 1)
