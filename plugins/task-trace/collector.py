#!/usr/bin/env python3
"""Fast local-only hook collector. stdout contains only a harmless JSON object."""

import argparse
import json
import os
from pathlib import Path
import sys

from events import EventStore, data_directory
from harnesses import canonical_harness, adapt_payload, FORMATS, hook_reply, payload_format


def _allowed(payload, config):
    if config.get("enabled") is not True:
        return False, "capture_disabled"
    scope = config.get("scope", "projects")
    if scope == "all":
        return True, None
    if scope != "projects":
        return False, "invalid_scope"
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip():
        return False, "missing_project_directory"
    current = Path(cwd).expanduser().resolve()
    roots = config.get("roots", [])
    if not isinstance(roots, list):
        return False, "invalid_project_roots"
    for root in roots:
        if not isinstance(root, str) or not root.strip():
            continue
        allowed = Path(root).expanduser().resolve()
        if current == allowed or allowed in current.parents:
            return True, None
    return False, "outside_project_scope"


def collect(payload, raw_json=None, data_dir=None, config=None, environ=None, harness="codex", format=None):
    environment = os.environ if environ is None else environ
    if environment.get("TASK_TRACE_INTERNAL") == "1":
        return {"captured": False, "reason": "internal_process"}
    if not isinstance(payload, dict):
        raise ValueError("Hook stdin must be one JSON object.")
    directory = data_directory(data_dir or environment.get("TASK_TRACE_DATA_DIR"))
    if config is None:
        from settings import read_settings
        config = read_settings(directory)["capture"]
    if not isinstance(config, dict):
        raise ValueError("Capture configuration must be an object.")
    harness = canonical_harness(harness)
    allowed, reason = _allowed(adapt_payload(payload, harness, format), config)
    if not allowed:
        return {"captured": False, "reason": reason}
    result = EventStore(directory).enqueue(payload, raw_json=raw_json, harness=harness, format=format)
    result["captured"] = True
    return result


def main():
    parser = argparse.ArgumentParser(description="Persist one harness hook event from stdin.")
    parser.add_argument("--data-dir")
    parser.add_argument("--harness", type=canonical_harness, default="codex")
    parser.add_argument("--format", choices=FORMATS)
    parser.add_argument("--context-only", action="store_true", help="Return the enabled native summary reminder without capturing an event.")
    parser.add_argument("--event", help="The tool's own event name, for tools that do not send it on stdin.")
    arguments = parser.parse_args()
    if arguments.harness == "claude-code" and os.environ.get("DEVIN_PROJECT_DIR"):
        # Devin reads Claude Code's settings and runs its hooks too: keep its sessions apart,
        # and record them once when Devin has Task Trace hooks of its own.
        from extra_harnesses import state
        if state("devin") == "installed":
            print("{}")
            return 0
        arguments.harness = "devin"
    payload = {}
    reply = {}
    try:
        if os.environ.get("TASK_TRACE_INTERNAL") != "1" or payload_format(arguments.harness, arguments.format) == "cursor":
            raw = sys.stdin.read()
            payload = json.loads(raw)
            directory = data_directory(arguments.data_dir)
            if arguments.context_only:
                from hook_context import summary_context
                # OpenCode and Kilo rebuild the system prompt for every model request, so the
                # card cannot be "sent once": it is always the full card and rules.
                print(json.dumps({"context": summary_context(arguments.harness, payload, directory, arguments.format,
                                                             stateless=arguments.harness in ("opencode", "kilo"))}))
                return 0
            from extra_harnesses import SPECS, normalize, context_reply, normalize_custom
            from harnesses import DEFAULT_FORMATS
            if arguments.harness not in SPECS and arguments.harness not in DEFAULT_FORMATS and arguments.harness != "devin":
                # A tool the person connected themselves: Task Trace's event names, flexible fields.
                payload = normalize_custom(arguments.event, payload)
                if payload is None:
                    print("{}")
                    return 0
                raw = json.dumps(payload, ensure_ascii=False)
            if arguments.harness in SPECS:
                # A tool with its own hook format: convert, record, and add the card where the tool allows it.
                native = arguments.event or (payload.get("hook_event_name") if isinstance(payload, dict) else None)
                payload = normalize(arguments.harness, native, payload, directory)
                if payload is None:
                    print("{}")
                    return 0
                collect(payload, raw_json=json.dumps(payload, ensure_ascii=False), data_dir=arguments.data_dir,
                        harness=arguments.harness, format=arguments.format)
                if native in SPECS[arguments.harness].get("start_opens_turn", ()):
                    opening = dict(payload, hook_event_name="UserPromptSubmit")
                    opening.setdefault("prompt", "")
                    collect(opening, raw_json=json.dumps(opening, ensure_ascii=False), data_dir=arguments.data_dir,
                            harness=arguments.harness, format=arguments.format)
                if SPECS[arguments.harness].get("context_event") == native:
                    from hook_context import summary_context
                    reply = context_reply(arguments.harness, native,
                                          summary_context(arguments.harness, payload, directory, arguments.format))
                print(reply if isinstance(reply, str) else json.dumps(reply))  # Kiro takes plain text.
                return 0
            reply = hook_reply(arguments.harness, payload, arguments.format)
            collect(payload, raw_json=raw, data_dir=arguments.data_dir, harness=arguments.harness, format=arguments.format)
            from hook_context import native_context_reply, permission_reply
            reply.update(native_context_reply(arguments.harness, payload, directory, arguments.format))
            reply.update(permission_reply(arguments.harness, payload, arguments.format))
    except Exception as error:
        # Advisory hook: never block or continue the user's agent turn.
        print("Task Trace capture failed: %s" % error, file=sys.stderr)
    print(json.dumps(reply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
