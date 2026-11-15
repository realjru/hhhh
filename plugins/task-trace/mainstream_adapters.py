"""Pure adapters for documented Cursor and Gemini CLI hook payloads.

Reference pages checked 2026-10-24:
  https://cursor.com/docs/hooks
  https://geminicli.com/docs/hooks/reference/
  https://geminicli.com/docs/hooks/

These functions neither read transcripts nor execute commands/write settings.
The caller retains the original payload and raw JSON as evidence. Only known
identity fields are projected; a missing identity is never guessed from a path,
model request, tool call, timestamp, prompt text, or local process environment.
"""

from pathlib import Path


CURSOR_EVENTS = (
    "sessionStart", "beforeSubmitPrompt", "postToolUse",
    "postToolUseFailure", "subagentStop",
    "afterAgentResponse", "stop", "sessionEnd",
)
GEMINI_EVENTS = (
    "SessionStart", "BeforeAgent", "BeforeTool", "AfterTool",
    "Notification", "AfterAgent", "SessionEnd",
)
SUPPORTED_EVENTS = {"cursor": CURSOR_EVENTS, "gemini": GEMINI_EVENTS}

_CURSOR_NAMES = {
    "sessionStart": "SessionStart", "sessionEnd": "SessionEnd",
    "beforeSubmitPrompt": "UserPromptSubmit",
    "preToolUse": "PreToolUse", "postToolUse": "PostToolUse",
    # A failed tool does not necessarily end the agent's turn.
    "postToolUseFailure": "PostToolUse",
    "subagentStart": "SubagentStart", "subagentStop": "SubagentStop",
    # Cursor emits this before a separate stop. It must not close the turn.
    "afterAgentResponse": "AgentResponse", "stop": "Stop",
}
_GEMINI_NAMES = {
    "SessionStart": "SessionStart", "SessionEnd": "SessionEnd",
    "BeforeAgent": "UserPromptSubmit", "AfterAgent": "Stop",
    "BeforeTool": "PreToolUse", "AfterTool": "PostToolUse",
}


def _format(value):
    value = {"gemini-cli": "gemini"}.get(value, value)
    if value not in SUPPORTED_EVENTS:
        raise ValueError("Unsupported native hook format: %s" % value)
    return value


def _text(value):
    """Validate identity without changing the original host value."""
    return value if isinstance(value, str) and value.strip() else None


def _copy_text(target, key, value, allow_empty=False):
    if isinstance(value, str) and (allow_empty or value.strip()):
        target[key] = value


def native_events(format):
    """Events registered by our observer (no model chunks or hidden thoughts).

    Cursor permission hooks require allow/deny responses; an empty observer
    response can block them. The default config deliberately observes completed
    tool actions instead, without participating in that permission decision.
    """
    return SUPPORTED_EVENTS[_format(format)]


def adapt_event(format, payload):
    """Return a fresh canonical payload, leaving the original JSON untouched.

    Unknown event names are retained for the core inbox to record and ignore.
    Cursor generation_id is documented as changing for each user message.
    Gemini's native hook schema has no stable round ID: omit turn_id so the
    durable collector can correlate BeforeAgent/AfterAgent in receipt order.
    """
    format = _format(format)
    if not isinstance(payload, dict):
        raise ValueError("Hook payload must be a JSON object.")
    name = _text(payload.get("hook_event_name"))
    if not name:
        raise ValueError("Hook payload requires hook_event_name.")
    mapping = _CURSOR_NAMES if format == "cursor" else _GEMINI_NAMES
    result = {"hook_event_name": mapping.get(name, name)}
    for key in ("cwd", "transcript_path", "timestamp", "session_title"):
        _copy_text(result, key, payload.get(key))
    if result["hook_event_name"] in ("PreToolUse", "PostToolUse"):
        # The tool call is what identifies a card update (seen dropped with Gemini CLI 0.66).
        _copy_text(result, "tool_name", payload.get("tool_name"))
        if isinstance(payload.get("tool_input"), (dict, str)):
            result["tool_input"] = payload["tool_input"]

    if format == "cursor":
        # conversation_id is the stable parent conversation, not generation_id.
        session = _text(payload.get("conversation_id")) or _text(payload.get("session_id"))
        if name in ("subagentStart", "subagentStop"):
            session = _text(payload.get("parent_conversation_id")) or session
            _copy_text(result, "agent_id", payload.get("subagent_id"))
        _copy_text(result, "session_id", session)
        _copy_text(result, "turn_id", payload.get("generation_id"))
        if "cwd" not in result:
            roots = payload.get("workspace_roots")
            # A multi-root workspace does not tell us which project is active.
            # Do not silently attribute a turn to the first unrelated root.
            if isinstance(roots, list) and len(roots) == 1:
                _copy_text(result, "cwd", roots[0])
        if name == "beforeSubmitPrompt":
            _copy_text(result, "prompt", payload.get("prompt"), allow_empty=True)
        elif name == "afterAgentResponse":
            _copy_text(result, "last_assistant_message", payload.get("text"), allow_empty=True)
        elif name == "stop":
            status = payload.get("status")
            if status == "aborted":
                result["hook_event_name"] = "Interrupt"
            elif status == "error":
                result["hook_event_name"] = "StopFailure"
                _copy_text(result, "error", payload.get("error_message"))
            elif status != "completed":
                # An unknown stop status is evidence, not a verified success.
                result["hook_event_name"] = name
    else:
        _copy_text(result, "session_id", payload.get("session_id"))
        if name in ("BeforeAgent", "AfterAgent"):
            _copy_text(result, "prompt", payload.get("prompt"), allow_empty=True)
        if name == "AfterAgent":
            _copy_text(result, "last_assistant_message", payload.get("prompt_response"), allow_empty=True)
        elif name == "Notification" and payload.get("notification_type") == "ToolPermission":
            result["hook_event_name"] = "PermissionRequest"
    return result


def configuration(format, command):
    """Create an official settings fragment; never install it or run command.

    `command` is a fully assembled, shell-quoted command from the configuration
    entry point. We preserve it exactly and add no agent-control output/async
    execution. The caller merges event arrays instead of replacing user hooks.
    """
    format = _format(format)
    if not _text(command):
        raise ValueError("Hook command must be a non-empty string.")
    if format == "cursor":
        return {"version": 1, "hooks": {
            name: [{"command": command}] for name in native_events(format)
        }}
    return {"hooks": {
        name: [{"hooks": [{"type": "command", "name": "task-trace-" + name,
                            "command": command, "timeout": 5000}]}]
        for name in native_events(format)
    }}


def default_config_path(format):
    """Suggested user-level location, whether or not that harness is installed."""
    format = _format(format)
    return Path.home() / (".cursor/hooks.json" if format == "cursor" else ".gemini/settings.json")


def hook_output(format, payload):
    """Schema-valid observational stdout for the events we install.

    Cursor's prompt hook requires a continue boolean. All our other installed
    hooks accept an empty output object. We never emit permission decisions,
    extra prompts, tool replacements, context changes, or retry instructions.
    Call this even when collection is disabled or fails so observation cannot
    accidentally block the user's prompt through an invalid response schema.
    """
    format = _format(format)
    if not isinstance(payload, dict):
        raise ValueError("Hook payload must be a JSON object.")
    if format == "cursor" and payload.get("hook_event_name") == "beforeSubmitPrompt":
        return {"continue": True}
    return {}


# Both names are useful to callers: native adapter API and collector vocabulary.
normalize_payload = adapt_event
config_patch = configuration
