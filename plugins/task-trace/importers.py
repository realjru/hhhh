"""Read-only discovery of local harness sessions on this Mac.

Hooks give live events, but only for harnesses the user configured, and only
from the moment they were installed. Most AI coding tools also keep their own
session history on disk. This module finds those stores automatically, reads
them incrementally (never writes to them) and turns them into the same
canonical events the hooks produce. Turn identities match the hook identities
(Codex ``turn_id``, Claude Code ``promptId``), so a session seen through both
channels becomes one task with one trace point per turn.

Supported stores (checked against real files on the developer's machine):
  * Codex CLI / Codex Desktop: ~/.codex/sessions/**/rollout-*.jsonl, plus
    ~/.codex/state_5.sqlite and session_index.jsonl for host titles.
  * Claude Code: ~/.claude/projects/<project>/<session>.jsonl.
  * GitHub Copilot app: ~/.copilot/session-store.db (sessions + turns).
  * Gemini CLI: ~/.gemini/tmp/<project>/chats/session-*.jsonl.

Anything else is reported as "not detected"; nothing is guessed.
"""
import datetime
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from events import _canonical, compact_payload
from origins import claude_origin, codex_origin, path_origin

TOOL_TEXT = 1500
PROMPT_TEXT = 20000


def _iso(value):
    if isinstance(value, (int, float)):
        if value > 10 ** 12:
            value /= 1000
        return datetime.datetime.fromtimestamp(value, datetime.timezone.utc).isoformat(timespec="microseconds")
    if isinstance(value, str) and value:
        try:
            parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=datetime.timezone.utc)
            return parsed.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")
        except ValueError:
            return None
    return None


def _clip(text, limit):
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False) if text is not None else ""
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    return text[:head] + "\n…[省略 %d 字符]…\n" % (len(text) - limit) + text[-(limit - head):]


class ImportState:
    """Per-file cursors stored next to the events (Task Trace's own DB)."""

    def __init__(self, store):
        self.store = store
        with store._transaction(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS import_files (
                path TEXT PRIMARY KEY, harness TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
                mtime_ns INTEGER NOT NULL DEFAULT 0, offset INTEGER NOT NULL DEFAULT 0,
                session_id TEXT, state_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL)""")

    def all(self):
        with self.store._transaction() as db:
            return {row["path"]: dict(row) for row in db.execute("SELECT * FROM import_files")}

    def get(self, path):
        with self.store._transaction() as db:
            row = db.execute("SELECT * FROM import_files WHERE path=?", (path,)).fetchone()
        return dict(row) if row else None

    def put(self, path, harness, size, mtime_ns, offset, session_id, state):
        with self.store._transaction(write=True) as db:
            db.execute("""INSERT INTO import_files(path,harness,size,mtime_ns,offset,session_id,state_json,updated_at)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime_ns=excluded.mtime_ns,
                offset=excluded.offset,session_id=excluded.session_id,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                       (path, harness, size, mtime_ns, offset, session_id, json.dumps(state, ensure_ascii=False),
                        datetime.datetime.now(datetime.timezone.utc).isoformat()))


class Emitter:
    """Collects canonical events for one file, then ingests them in one batch."""

    def __init__(self, harness, format, backfill_before, origin_key):
        self.harness, self.format = harness, format
        self.backfill_before = backfill_before
        self.origin_key = origin_key
        self.items = []

    def emit(self, payload, unique):
        payload = {key: value for key, value in payload.items() if value is not None}
        payload["task_trace_import"] = self.origin_key
        if self.format == "claude-code" and str(payload.get("turn_id", "")).startswith("prompt:"):
            # Claude's adapter derives the round from prompt_id, like its hooks do.
            payload.setdefault("prompt_id", payload["turn_id"][7:])
        occurred = payload.get("timestamp")
        if self.backfill_before and isinstance(occurred, str) and occurred < self.backfill_before:
            payload["task_trace_backfill"] = True
        event_id = "import_" + hashlib.sha256((self.harness + "\0" + unique).encode()).hexdigest()
        self.items.append({"event_id": event_id, "payload": compact_payload(payload),
                           "harness": self.harness, "format": self.format})


# ------------------------------------------------------------------ Codex

class CodexReader:
    harness, format = "codex", "codex"

    def __init__(self, home):
        self.root = Path(os.environ.get("CODEX_HOME") or home / ".codex")

    def detected(self):
        return (self.root / "sessions").is_dir()

    def files(self):
        result = []
        for base in ("sessions", "archived_sessions"):
            result.extend(glob.glob(str(self.root / base / "**" / "rollout-*.jsonl"), recursive=True))
        return result

    def titles(self):
        """Host-generated thread names (Codex titles its threads itself)."""
        titles, archived = {}, set()
        index = self.root / "session_index.jsonl"
        if index.is_file():
            try:
                for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("id") and row.get("thread_name"):
                        titles[row["id"]] = row["thread_name"]
            except OSError:
                pass
        database = self.root / "state_5.sqlite"
        if database.is_file():
            try:
                connection = sqlite3.connect("file:%s?mode=ro" % database, uri=True, timeout=2)
                try:
                    for row in connection.execute("SELECT id,COALESCE(NULLIF(name,''),NULLIF(title,'')),archived FROM threads"):
                        if row[1]:
                            titles[row[0]] = row[1]
                        if row[2]:
                            archived.add(row[0])
                finally:
                    connection.close()
            except sqlite3.Error:
                pass
        return titles, archived

    def read(self, path, start, state, emit, context):
        """Parse complete lines from ``start``; return the new offset."""
        meta = state.get("meta")
        turn = state.get("turn")
        offset = start
        with open(path, "rb") as handle:
            handle.seek(start)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break  # The host is still writing this line.
                line_start = offset
                offset += len(raw)
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                kind = record.get("type")
                body = record.get("payload") if isinstance(record.get("payload"), dict) else {}
                timestamp = _iso(record.get("timestamp"))
                if kind == "session_meta":
                    # Forked and subagent rollouts also carry the parent's
                    # session_meta after their own; the first one is this file's.
                    if not meta:
                        meta = {k: body.get(k) for k in ("id", "session_id", "cwd", "originator", "source", "thread_source", "timestamp")}
                        state["meta"] = meta
                    continue
                if not meta:
                    continue
                session = meta.get("id") or meta.get("session_id")
                base = {"session_id": session, "transcript_path": str(path), "cwd": meta.get("cwd"), "timestamp": timestamp}
                origin = context["origin"](meta)
                if kind == "turn_context" and body.get("turn_id"):
                    turn = body["turn_id"]
                    if body.get("cwd"):
                        meta["cwd"] = body["cwd"]
                    continue
                if kind != "event_msg":
                    continue
                event = body.get("type")
                if event == "task_started":
                    turn = body.get("turn_id") or turn
                    if not state.get("started"):
                        state["started"] = True
                        emit(dict(base, hook_event_name="SessionStart", task_trace_origin=origin,
                                  session_title=context["title"](session)), "start:" + str(path))
                    continue
                if event == "item_completed" and isinstance(body.get("item"), dict):
                    item = body["item"]
                    turn = body.get("turn_id") or turn
                    if not turn:
                        continue
                    item_type = item.get("type")
                    unique = "%s:%s:%s" % (session, turn, item.get("id") or line_start)
                    if item_type == "UserMessage":
                        text = "\n".join(part.get("text", "") for part in item.get("content", [])
                                         if isinstance(part, dict) and part.get("type") in ("text", "Text"))
                        if text.strip():
                            emit(dict(base, hook_event_name="UserPromptSubmit", turn_id=turn,
                                      prompt=_clip(text, PROMPT_TEXT), task_trace_origin=origin,
                                      session_title=context["title"](session)), unique)
                    elif item_type in ("CommandExecution", "FileChange", "McpToolCall", "WebSearch", "Extension"):
                        if context["hooked"](session, turn):
                            continue
                        emit(dict(base, hook_event_name="PostToolUse", turn_id=turn, **self._tool(item)), unique)
                    continue
                if event == "task_complete" and body.get("turn_id"):
                    message = body.get("last_agent_message")
                    error = body.get("error") if isinstance(body.get("error"), dict) else None
                    payload = dict(base, hook_event_name="Stop", turn_id=body["turn_id"],
                                   last_assistant_message=message if isinstance(message, str) else "")
                    if error and not message:
                        payload["hook_event_name"] = "StopFailure"
                        payload["error"] = _clip(error.get("message") or "", 500)
                    emit(payload, "%s:%s:complete" % (session, body["turn_id"]))
                elif event == "turn_aborted" and body.get("turn_id"):
                    emit(dict(base, hook_event_name="Interrupt", turn_id=body["turn_id"]),
                         "%s:%s:aborted" % (session, body["turn_id"]))
        state["turn"] = turn
        return offset

    @staticmethod
    def _tool(item):
        kind = item.get("type")
        if kind == "CommandExecution":
            command = item.get("command")
            if isinstance(command, list):
                command = command[-1] if len(command) >= 3 and command[1] in ("-lc", "-c") else " ".join(map(str, command))
            return {"tool_name": "exec_command", "tool_input": {"command": _clip(command, 600)},
                    "tool_response": {"exit_code": item.get("exit_code"), "status": item.get("status"),
                                      "output": _clip(item.get("aggregated_output") or item.get("stdout") or "", TOOL_TEXT)}}
        if kind == "FileChange":
            changes = item.get("changes")
            files = []
            if isinstance(changes, dict):
                files = list(changes)[:30]
            elif isinstance(changes, list):
                files = [c.get("path") for c in changes if isinstance(c, dict)][:30]
            return {"tool_name": "apply_patch", "tool_input": {"files": files}, "tool_response": {"status": item.get("status")}}
        if kind == "McpToolCall":
            return {"tool_name": "%s.%s" % (item.get("server"), item.get("tool")),
                    "tool_input": _clip(item.get("arguments"), 600),
                    "tool_response": _clip(item.get("result"), TOOL_TEXT)}
        return {"tool_name": str(kind), "tool_input": _clip({k: v for k, v in item.items() if k not in ("id", "type")}, 600)}


# ------------------------------------------------------------- Claude Code

class ClaudeReader:
    harness, format = "claude-code", "claude-code"
    END_SUBTYPES = ("turn_duration", "stop_hook_summary")

    def __init__(self, home):
        self.root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")

    def detected(self):
        return (self.root / "projects").is_dir()

    def files(self):
        # Top-level session files only; <session>/subagents/*.jsonl are child agents.
        return glob.glob(str(self.root / "projects" / "*" / "*.jsonl"))

    @staticmethod
    def _text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text")
        return ""

    @staticmethod
    def _end_key(turn):
        # A failure and a normal end are different events (a re-read after an
        # importer fix must not be deduplicated against the old Stop).
        # The final text is part of the identity, so a re-read that corrects a
        # round's ending (e.g. after an importer fix) replaces the old one.
        if turn.get("error") and not turn.get("last_text"):
            return "stopfail:" + turn["id"]
        return "stop:%s:%s" % (turn["id"], hashlib.sha256(turn.get("last_text", "").encode()).hexdigest()[:12])

    @staticmethod
    def _end(base, turn, title=None, **extra):
        if turn.get("error") and not turn.get("last_text"):
            return dict(base, hook_event_name="StopFailure", turn_id=turn["id"], error=turn["error"], session_title=title, **extra)
        return dict(base, hook_event_name="Stop", turn_id=turn["id"], last_assistant_message=turn.get("last_text", ""),
                    session_title=title, **extra)

    def read(self, path, start, state, emit, context):
        offset = start
        turn = state.get("turn")  # {"id", "prompt_at", "last_text", "closed"}
        tools = state.setdefault("tools", {})
        with open(path, "rb") as handle:
            handle.seek(start)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break
                offset += len(raw)
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                kind = record.get("type")
                session = record.get("sessionId") or state.get("session")
                if not session:
                    continue
                state["session"] = session
                if record.get("cwd"):
                    state["cwd"] = record["cwd"]
                if record.get("entrypoint") and not state.get("entrypoint"):
                    state["entrypoint"] = record["entrypoint"]
                if kind in ("ai-title", "custom-title", "summary"):
                    value = record.get("customTitle") or record.get("aiTitle") or record.get("title") or record.get("summary")
                    if isinstance(value, str) and value.strip():
                        if kind == "custom-title" or not state.get("custom_title"):
                            state["title"] = value.strip()[:200]
                        if kind == "custom-title":
                            state["custom_title"] = True
                    continue
                if record.get("isSidechain"):
                    continue
                timestamp = _iso(record.get("timestamp"))
                origin = context["origin"](state)
                base = {"session_id": session, "transcript_path": str(path), "cwd": state.get("cwd"), "timestamp": timestamp}
                if not state.get("started") and kind in ("user", "assistant"):
                    state["started"] = True
                    emit(dict(base, hook_event_name="SessionStart", task_trace_origin=origin,
                              session_title=state.get("title")), "start:" + session)
                if kind == "system":
                    subtype = record.get("subtype")
                    if subtype == "away_summary" and isinstance(record.get("content"), str):
                        state["recap"] = record["content"].split(" (disable recaps")[0].strip()[:600]
                        state["recap_at"] = timestamp
                        if turn:
                            emit(dict(base, hook_event_name="AgentResponse", turn_id=turn["id"], last_assistant_message="",
                                      task_trace_recap=state["recap"]), "recap:" + str(record.get("uuid")))
                    if subtype in self.END_SUBTYPES and turn and not turn.get("closed"):
                        turn["closed"] = True
                        emit(self._end(base, turn, title=state.get("title"), task_trace_origin=origin), self._end_key(turn))
                    continue
                message = record.get("message") if isinstance(record.get("message"), dict) else {}
                content = message.get("content")
                if kind == "user":
                    results = [part for part in content if isinstance(part, dict) and part.get("type") == "tool_result"] if isinstance(content, list) else []
                    if results:
                        if turn and not context["hooked"](session, turn["id"]):
                            for part in results:
                                call = tools.pop(part.get("tool_use_id"), None) or {}
                                emit(dict(base, hook_event_name="PostToolUse", turn_id=turn["id"],
                                          tool_name=call.get("name", "tool"), tool_input=_clip(call.get("input"), 600),
                                          tool_response=_clip(part.get("content"), TOOL_TEXT),
                                          tool_use_id=part.get("tool_use_id")), "tool:" + str(part.get("tool_use_id")))
                        continue
                    text = self._text(content)
                    if record.get("isMeta") or not text.strip():
                        continue
                    if "[Request interrupted by user" in text:
                        if turn and not turn.get("closed"):
                            turn["closed"] = True
                            emit(dict(base, hook_event_name="Interrupt", turn_id=turn["id"]), "interrupt:" + turn["id"])
                        continue
                    stripped = text.lstrip()
                    if stripped.startswith(("<local-command", "<command-name>", "<bash-input>", "<bash-stdout>", "<task-notification")):
                        continue
                    origin_kind = (record.get("origin") or {}).get("kind") if isinstance(record.get("origin"), dict) else None
                    if origin_kind not in (None, "human"):
                        continue  # Notifications and host-initiated input belong to the running turn.
                    prompt_id = record.get("promptId") or record.get("uuid")
                    turn_id = "prompt:" + prompt_id
                    if turn and turn["id"] != turn_id and not turn.get("closed"):
                        # A new prompt before an end marker: close the old round with what it said.
                        turn["closed"] = True
                        emit(self._end(base, turn), self._end_key(turn))
                    if not turn or turn["id"] != turn_id:
                        turn = {"id": turn_id, "last_text": "", "closed": False}
                    emit(dict(base, hook_event_name="UserPromptSubmit", prompt_id=prompt_id, turn_id=turn_id,
                              prompt=_clip(text, PROMPT_TEXT), session_title=state.get("title"),
                              task_trace_origin=origin), "prompt:" + str(record.get("uuid")))
                elif kind == "assistant" and turn:
                    if record.get("isApiErrorMessage"):
                        # Host-generated error (e.g. login expired), not the model's work.
                        turn["error"] = self._text(content)[:300] or str(record.get("error") or "error")
                        continue
                    turn.pop("error", None)
                    if isinstance(content, list):
                        for part in content:
                            if not isinstance(part, dict):
                                continue
                            if part.get("type") == "text" and part.get("text", "").strip():
                                turn["last_text"] = part["text"]
                            elif part.get("type") == "tool_use" and part.get("id"):
                                tools[part["id"]] = {"name": part.get("name"), "input": part.get("input")}
                                if len(tools) > 200:
                                    tools.pop(next(iter(tools)))
        if state.get("title") and state.get("title") != state.get("title_sent") and state.get("session"):
            # Hosts name a session after its first turns; carry the name over.
            state["title_sent"] = state["title"]
            emit({"hook_event_name": "SessionStart", "session_id": state["session"], "transcript_path": str(path),
                  "cwd": state.get("cwd"), "session_title": state["title"]}, "title:%s:%s" % (state["session"], state["title"]))
        state["turn"] = turn
        return offset


# ------------------------------------------------------- GitHub Copilot app

class GeminiReader:
    harness, format = "gemini-cli", "generic"

    def __init__(self, home):
        self.root = home / ".gemini" / "tmp"

    def detected(self):
        return self.root.is_dir()

    def files(self):
        return glob.glob(str(self.root / "*" / "chats" / "session-*.json*"))

    def read(self, path, start, state, emit, context):
        header, messages = {}, []
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return start
        if path.endswith(".json"):
            try:
                document = json.loads(text)
                header, messages = document, document.get("messages", [])
            except ValueError:
                return start
        else:
            for line in text.splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if "$set" in row and isinstance(row["$set"].get("messages"), list):
                    messages = row["$set"]["messages"]
                elif isinstance(row, dict) and row.get("sessionId"):
                    header = row
        session = header.get("sessionId")
        if not session:
            return start
        root_file = Path(path).parent.parent / ".project_root"
        cwd = root_file.read_text(encoding="utf-8").strip() if root_file.is_file() else None
        seen = set(state.get("seen", []))
        turn = state.get("turn")
        base = {"session_id": session, "cwd": cwd}
        if not state.get("started"):
            state["started"] = True
            emit(dict(base, hook_event_name="SessionStart", timestamp=_iso(header.get("startTime")),
                      task_trace_origin="interactive"), "start:" + session)
        for message in messages:
            if not isinstance(message, dict) or message.get("id") in seen:
                continue
            content = message.get("content")
            text = content if isinstance(content, str) else "\n".join(
                part.get("text", "") for part in content or [] if isinstance(part, dict))
            if message.get("type") == "user" and text.strip() and not text.lstrip().startswith("<session_context>"):
                turn = "msg:" + str(message.get("id"))
                emit(dict(base, hook_event_name="UserPromptSubmit", turn_id=turn, timestamp=_iso(message.get("timestamp")),
                          prompt=_clip(text, PROMPT_TEXT), event_id="prompt:" + str(message.get("id"))), "prompt:" + str(message.get("id")))
            elif message.get("type") in ("gemini", "model", "assistant") and turn and text.strip():
                emit(dict(base, hook_event_name="Stop", turn_id=turn, timestamp=_iso(message.get("timestamp")),
                          last_assistant_message=_clip(text, PROMPT_TEXT), event_id="reply:" + str(message.get("id"))),
                     "reply:" + str(message.get("id")))
            seen.add(message.get("id"))
        state["seen"] = sorted(x for x in seen if x)
        state["turn"] = turn
        return Path(path).stat().st_size


class InboxReader:
    """Zero-code connection for custom agents: append JSON lines to a file.

    <data dir>/inbox/<agent-id>/<anything>.jsonl, one event per line, e.g.
      {"hook_event_name":"UserPromptSubmit","session_id":"s1","turn_id":"t1","prompt":"…","cwd":"/abs/project"}
      {"hook_event_name":"PostToolUse","session_id":"s1","turn_id":"t1","tool_name":"bash","tool_input":{…},"tool_response":"…"}
      {"hook_event_name":"Stop","session_id":"s1","turn_id":"t1","last_assistant_message":"…"}
    Optional: timestamp, session_title, event_id. The directory name is the
    agent's identity (lowercase letters, digits, - and _).
    """
    format = "generic"
    EVENTS = ("SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "StopFailure",
              "Interrupt", "AgentResponse", "PermissionRequest")

    def __init__(self, harness, folder):
        self.harness, self.folder = harness, Path(folder)

    def detected(self):
        return self.folder.is_dir()

    def files(self):
        return glob.glob(str(self.folder / "*.jsonl"))

    def read(self, path, start, state, emit, context):
        offset = start
        with open(path, "rb") as handle:
            handle.seek(start)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break
                line_start = offset
                offset += len(raw)
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if (not isinstance(event, dict) or event.get("hook_event_name") not in self.EVENTS
                        or not isinstance(event.get("session_id"), str) or not event["session_id"].strip()):
                    continue
                payload = {k: v for k, v in event.items() if k != "task_trace_origin"}
                payload.setdefault("timestamp", _iso(time.time()))
                if isinstance(payload.get("timestamp"), (int, float)):
                    payload["timestamp"] = _iso(payload["timestamp"])
                unique = "%s:%s" % (event.get("event_id") or "%s@%d" % (path, line_start), event["session_id"])
                emit(payload, unique)
        return offset


READERS = (CodexReader, ClaudeReader, GeminiReader)


class Importer:
    def __init__(self, events, home=None, readers=READERS):
        self.events = events
        events._schema()
        self.store = events.store
        self.home = Path(home or Path.home())
        self.readers = [reader(self.home) for reader in readers]
        self.state = ImportState(self.store)
        self.data_dir = Path(self.store.data_dir).resolve()
        self.status = {}
        for reader in self.readers:
            try:
                detected = reader.detected()
            except OSError:
                detected = False
            self.status[reader.harness] = {"detected": detected, "files": 0, "imported_files": 0, "error": None, "pending": 0}
        with self.store._transaction(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS trace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            row = db.execute("SELECT value FROM trace_meta WHERE key='import_started_at'").fetchone()
            if row is None:
                started = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")
                db.execute("INSERT INTO trace_meta VALUES ('import_started_at',?)", (started,))
            else:
                started = row[0]
        # History that existed before Task Trace first looked is not "new" for the user.
        self.backfill_before = started

    def _hooked(self, harness):
        """True if live hooks already delivered tool events for this turn."""
        def check(session, turn):
            with self.store._transaction() as db:
                return db.execute("""SELECT 1 FROM capture_events WHERE harness=? AND session_id=? AND turn_id=?
                    AND origin='hook' AND event_name='PostToolUse' LIMIT 1""",
                                  (harness, session, turn)).fetchone() is not None
        return check

    def scan(self, budget=3.0, max_files=None):
        """Import new content from every detected store within a time budget."""
        deadline = time.monotonic() + budget
        totals = {"files": 0, "events": 0, "pending": 0}
        inbox = []
        try:
            from harnesses import canonical_harness
            for folder in sorted((self.data_dir / "inbox").glob("*")):
                try:
                    if folder.is_dir():
                        inbox.append(InboxReader(canonical_harness(folder.name), folder))
                except ValueError:
                    continue  # Not a valid agent id.
        except OSError:
            pass
        for reader in self.readers + inbox:
            harness = reader.harness
            info = self.status.setdefault(harness, {"detected": False, "files": 0, "imported_files": 0, "error": None})
            info["detected"] = reader.detected()
            if not info["detected"]:
                continue
            context = {"hooked": self._hooked(harness), "title": lambda session: None}
            if isinstance(reader, CodexReader):
                # Host titles change rarely; re-read only when their stores change.
                stamp = tuple(os.stat(p).st_mtime_ns if os.path.exists(p) else 0 for p in (
                    str(reader.root / "state_5.sqlite"), str(reader.root / "state_5.sqlite-wal"), str(reader.root / "session_index.jsonl")))
                if stamp != getattr(self, "_codex_stamp", None):
                    self._codex_titles = reader.titles()
                    self._codex_stamp = stamp
                    self._sync_titles(harness, self._codex_titles[0])
                titles, archived = self._codex_titles
                context["title"] = titles.get
                context["origin"] = lambda meta, archived=archived: (
                    path_origin(meta.get("cwd"), self.data_dir) or
                    ("archived" if meta.get("id") in archived and codex_origin(meta) == "interactive" else codex_origin(meta)))
            elif isinstance(reader, ClaudeReader):
                context["origin"] = lambda state: path_origin(state.get("cwd"), self.data_dir) or claude_origin(state.get("entrypoint")) or "interactive"
            else:
                context["origin"] = lambda value: "interactive"
            try:
                files = reader.files()
            except OSError as error:
                info["error"] = str(error)[:200]
                continue
            info["files"] = len(files)
            pending = []
            cursors = self.state.all()
            for path in files:
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                size, mtime = stat.st_size, stat.st_mtime_ns
                if path.endswith(".db"):
                    # SQLite stores keep recent writes in the -wal file.
                    try:
                        wal = os.stat(path + "-wal")
                        size, mtime = size + wal.st_size, max(mtime, wal.st_mtime_ns)
                    except OSError:
                        pass
                cursor = cursors.get(path)
                if cursor and cursor["size"] == size and cursor["mtime_ns"] == mtime:
                    continue
                pending.append((mtime, path, (size, mtime, stat.st_size), cursor))
            # Recent sessions first, so live work appears before old history.
            pending.sort(reverse=True)
            info["pending"] = len(pending)
            for _, path, (size, mtime, file_size), cursor in pending:
                if time.monotonic() > deadline or (max_files and totals["files"] >= max_files):
                    totals["pending"] += 1
                    continue
                start = cursor["offset"] if cursor and cursor["offset"] <= file_size else 0
                state = json.loads(cursor["state_json"]) if cursor and start else {}
                emitter = Emitter(harness, reader.format, self.backfill_before, harness + ":" + str(path))
                try:
                    offset = reader.read(path, start, state, emitter.emit, context)
                except (OSError, ValueError) as error:
                    info["error"] = ("%s: %s" % (Path(path).name, error))[:200]
                    continue
                if emitter.items:
                    self.events.ingest(emitter.items)
                session = state.get("session") or (state.get("meta") or {}).get("id")
                self.state.put(path, harness, size, mtime, offset, session, state)
                totals["files"] += 1
                totals["events"] += len(emitter.items)
                info["imported_files"] = info.get("imported_files", 0) + 1
            info["pending"] = max(0, info["pending"] - info.get("imported_files", 0))
        return totals

    def _sync_titles(self, harness, titles):
        """Renames in the host (or titles it generated later) reach existing tasks."""
        if not titles:
            return
        with self.store._transaction(write=True) as db:
            rows = db.execute("SELECT source_key,session_id,session_title FROM capture_threads WHERE harness=?", (harness,)).fetchall()
            for row in rows:
                title = titles.get(row["session_id"])
                if title and title != row["session_title"] and len(title) <= 500:
                    db.execute("UPDATE capture_threads SET session_title=? WHERE source_key=?", (title, row["source_key"]))

    def capabilities(self):
        return self.status
