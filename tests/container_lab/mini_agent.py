#!/usr/bin/env python3
"""mini-agent: a deliberately small coding agent with its own hook format.

Used in the lab to check that Task Trace's "Add another tool" instructions let an
AI connect a tool Task Trace knows nothing about. Its hooks are NOT Claude Code's.

Usage:
  mini-agent [--session ID] [--yes] "your message"     one turn (a new session unless --session is given)

Every shell command is shown and needs your "y" first; --yes (or "auto_approve": true in
the config) runs them without asking. Without a terminal to ask, commands are declined.

Configuration: ~/.mini-agent/config.json
  {
    "model": "deepseek-chat",
    "base_url": "https://api.deepseek.com/v1",
    "api_key_env": "DEEPSEEK_API_KEY",      (or "api_key": "sk-…")
    "auto_approve": false,
    "hooks": [ {"on": "<event>", "run": "<shell command>"} ]
  }

Hook events (the "on" value):
  start         a new session begins
  message       the user sent a message (before the model sees it)
  before_shell  the agent is about to run a shell command
  done          the agent finished its reply for this message
  error         the turn failed
  end           the process is about to exit

Each hook command runs through /bin/sh with one JSON object on stdin:
  {"event": "...", "sid": "<session id>", "workdir": "<current directory>",
   "text": "<user message, on message>", "answer": "<final reply, on done>", "cmd": "<command, on before_shell>"}
If a "message" hook prints a JSON object with an "inject" string, that text is given
to the model as extra system context for this turn. Other output is ignored.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import uuid

HOME = Path.home() / ".mini-agent"
CONFIG = HOME / "config.json"


def config():
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


def hooks(event, payload):
    """Run every hook for this event; collect the text "message" hooks want injected."""
    injected = []
    for hook in config().get("hooks", []):
        if hook.get("on") != event or not hook.get("run"):
            continue
        try:
            done = subprocess.run(hook["run"], shell=True, input=json.dumps(dict(payload, event=event)),
                                  capture_output=True, text=True, timeout=15)
            output = done.stdout.strip()
            if event == "message" and output.startswith("{"):
                text = json.loads(output).get("inject")
                if isinstance(text, str) and text.strip():
                    injected.append(text)
        except (subprocess.SubprocessError, ValueError, OSError):
            pass
    return injected


def ask(command):
    """Show the command and run it only on "y" (no terminal to ask: decline)."""
    if not sys.stdin.isatty():
        return False
    print("\n$ " + command, file=sys.stderr)
    return input("Run it? [y/N] ").strip().lower() in ("y", "yes")


def chat(messages):
    settings = config()
    request = urllib.request.Request(
        settings.get("base_url", "https://api.deepseek.com/v1").rstrip("/") + "/chat/completions",
        data=json.dumps({"model": settings.get("model", "deepseek-chat"), "messages": messages, "tools": [{
            "type": "function", "function": {"name": "shell", "description": "Run a shell command in the working directory and return its output.",
                                             "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}]}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + (settings.get("api_key") or os.environ.get(settings.get("api_key_env", "DEEPSEEK_API_KEY"), ""))})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)["choices"][0]["message"]


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    session, approve = None, config().get("auto_approve") is True
    while argv and argv[0] in ("--session", "--yes"):
        if argv[0] == "--yes":
            approve, argv = True, argv[1:]
        else:
            session, argv = argv[1], argv[2:]
    text = " ".join(argv)
    HOME.mkdir(exist_ok=True)
    (HOME / "sessions").mkdir(exist_ok=True)
    new = session is None
    session = session or uuid.uuid4().hex[:12]
    store = HOME / "sessions" / (session + ".json")
    history = json.loads(store.read_text()) if store.exists() else [
        {"role": "system", "content": "You are mini-agent, a coding assistant in a terminal. Use the shell tool to act. Your own documentation: run `mini-agent --help`."}]
    base = {"sid": session, "workdir": os.getcwd()}
    if new:
        hooks("start", base)
    extra = hooks("message", dict(base, text=text))
    turn = history + [{"role": "system", "content": item} for item in extra] + [{"role": "user", "content": text}]
    history.append({"role": "user", "content": text})
    try:
        for _ in range(60):
            reply = chat(turn)
            turn.append(reply)
            history.append(reply)
            calls = reply.get("tool_calls") or []
            if not calls:
                break
            for call in calls:
                command = json.loads(call["function"]["arguments"]).get("command", "")
                if not approve and not ask(command):
                    result = {"role": "tool", "tool_call_id": call["id"], "content": "The user declined to run this command."}
                    turn.append(result)
                    history.append(result)
                    continue
                hooks("before_shell", dict(base, cmd=command))
                done = subprocess.run(["/bin/bash", "-lc", command], capture_output=True, text=True, timeout=300)
                result = {"role": "tool", "tool_call_id": call["id"], "content": (done.stdout + done.stderr)[-4000:] or "(no output)"}
                turn.append(result)
                history.append(result)
        answer = reply.get("content") or ""
        print(answer)
        hooks("done", dict(base, answer=answer))
    except Exception as error:
        hooks("error", dict(base, answer=str(error)))
        print("mini-agent error:", error, file=sys.stderr)
        return 1
    finally:
        store.write_text(json.dumps(history, ensure_ascii=False))
        hooks("end", base)
    print("[session %s]" % session, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
