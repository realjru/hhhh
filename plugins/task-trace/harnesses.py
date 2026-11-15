"""Explicit harness identity and format routing for local event adapters.

The harness comes from the installed command, never from untrusted event text.
Payloads are not rewritten: transport metadata is stored in the spool envelope.
"""

import re

CODEX_EVENTS = (
    "SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse",
    "PermissionRequest", "SubagentStart", "SubagentStop", "Stop", "Interrupt",
)
CLAUDE_EVENTS = tuple(name for name in CODEX_EVENTS if name != "Interrupt") + ("StopFailure",)
HARNESS_EVENTS = {"codex": CODEX_EVENTS, "claude-code": CLAUDE_EVENTS}
HARNESS_LABELS = {"codex": "Codex", "claude-code": "Claude Code"}
FORMATS = ("codex", "claude-code", "cursor", "gemini", "opencode", "generic")
# CLIs whose hooks copy Claude Code's (same config shape, events and stdin fields).
CLAUDE_COMPATIBLE = {
    "factory-droid": "~/.factory/settings.json",
    "qwen-code": "~/.qwen/settings.json",
    "codebuddy": "~/.codebuddy/settings.json",
}
# No longer supported. Their hooks are ignored if still installed, and removed by "Uninstall Task Trace".
# Factory Droid: the interactive UI needs a Factory account to test, and `droid exec` sends no prompt event.
RETIRED = {"factory-droid": "Factory Droid"}

DEFAULT_FORMATS = {"codex": "codex", "claude-code": "claude-code", "cursor": "cursor",
                   "gemini-cli": "gemini", "opencode": "generic", "kilo": "generic",
                   "devin": "claude-code", **{name: "claude-code" for name in CLAUDE_COMPATIBLE}}
# Other formats are converted to Claude Code's shape by the collector (extra_harnesses.normalize).
from extra_harnesses import SPECS as EXTRA_SPECS
DEFAULT_FORMATS.update({name: "claude-code" for name in EXTRA_SPECS})
CANONICAL_EVENTS = tuple(dict.fromkeys(CODEX_EVENTS + CLAUDE_EVENTS + ("AgentResponse",)))


def canonical_harness(value="codex"):
    value = {"claude": "claude-code", "gemini": "gemini-cli"}.get(value, value) if isinstance(value, str) else value
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value):
        raise ValueError("Harness ID must match [a-z][a-z0-9_-]{0,63}.")
    return value


def payload_format(harness, format=None):
    result = format or DEFAULT_FORMATS.get(canonical_harness(harness), "generic")
    if result not in FORMATS:
        raise ValueError("Unsupported payload format: %s" % result)
    return result


def adapt_payload(payload, harness, format=None):
    """Return a canonical view; never mutate the host's evidence payload."""
    format = payload_format(harness, format)
    if not isinstance(payload, dict):
        raise ValueError("Hook stdin must be one JSON object.")
    result = dict(payload)
    if format == "claude-code":
        prompt_id = payload.get("prompt_id")
        result["turn_id"] = "prompt:" + prompt_id if isinstance(prompt_id, str) and prompt_id.strip() else None
    elif format in ("cursor", "gemini"):
        from mainstream_adapters import adapt_event
        result = adapt_event(format, payload)
        if not isinstance(result, dict):
            raise ValueError("Harness adapter must return an object.")
    return result


def explicit_round_id(payload, harness, format=None):
    """Return a real adapter-specific round identifier, if supplied by the host."""
    value = adapt_payload(payload, harness, format).get("turn_id")
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def hook_events(harness, format=None):
    format = payload_format(harness, format)
    return HARNESS_EVENTS.get(format, CANONICAL_EVENTS)


def hook_reply(harness, payload, format=None):
    format = payload_format(harness, format)
    if format in ("cursor", "gemini"):
        from mainstream_adapters import hook_output
        return hook_output(format, payload)
    return {}
