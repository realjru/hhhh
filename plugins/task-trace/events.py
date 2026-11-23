"""Durable hook inbox and deterministic projection into Task Trace cards.

Collection only writes a fsynced spool file. A separate service imports and
projects events transactionally; no model or subprocess is used here, and of a
host transcript only its first-line session metadata is read (never content).
Hook text is evidence, never executable instructions.
"""

import datetime
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from store import Store, _now
from harnesses import canonical_harness, explicit_round_id, hook_events, payload_format, adapt_payload, CANONICAL_EVENTS
from heuristics import UNTITLED, auto_summary, auto_title, is_automated, node_summary
from origins import path_origin, transcript_origin
from checkpoint import apply as apply_checkpoint, digest as checkpoint_digest, fold, unfold

# Where a session came from. Only "interactive" sessions are a person's tasks
# by default; the rest stay stored but hidden until the user shows them.
ORIGINS = ("interactive", "exec", "subagent", "automated", "internal", "scratch", "archived")
CHECKPOINT_SCRIPT = "trace_checkpoint.py"


def checkpoint_command(payload, data_dir=None):
    """Return {"delta"} / {"error"} only for the exact checkpoint command shape."""
    from checkpoint_command import parse
    tool = payload.get("tool_input")
    command = tool.get("command") or tool.get("cmd") if isinstance(tool, dict) else tool
    if isinstance(command, list):
        # Codex may report argv, e.g. ["/bin/zsh", "-lc", "<command>"].
        command = command[-1] if len(command) >= 3 and command[1] in ("-lc", "-c") else None
    return parse(command, data_dir) if isinstance(command, str) else None


SUPPORTED_EVENTS = frozenset(CANONICAL_EVENTS)
# Tool output can be megabytes. Evidence keeps its head and tail; larger
# payloads made the database huge and summary context unusable.
FIELD_LIMIT = 12000
RAW_LIMIT = 32768


def _first_codex_meta(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            record = json.loads(handle.readline(4 * 1024 * 1024))
    except (OSError, ValueError):
        return None
    if isinstance(record, dict) and record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
        return record["payload"]
    return None


def data_directory(data_dir=None):
    from portable import default_data_dir
    return Path(data_dir or os.environ.get("TASK_TRACE_DATA_DIR") or default_data_dir()).expanduser()


def _string(value):
    return value if isinstance(value, str) and value.strip() else None


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _path(value):
    # String normalisation only: resolving would touch protected folders
    # (e.g. ~/Documents) and make macOS ask the app for access.
    from origins import normalize_path
    return normalize_path(value) if _string(value) else None


def _event_time(payload, fallback):
    value = payload.get("timestamp", payload.get("occurred_at"))
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value > 10**12:
                value /= 1000
            return datetime.datetime.fromtimestamp(value, datetime.timezone.utc).isoformat(timespec="microseconds")
        if isinstance(value, str):
            parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError, OSError):
        pass
    return fallback


def _clip_text(text):
    if len(text) <= FIELD_LIMIT:
        return text
    return text[:8000] + "\n…[Task Trace 省略 %d 字符]…\n" % (len(text) - 11000) + text[-3000:]


def compact_payload(payload):
    """Bound each top-level field; identity fields are always small."""
    result = {}
    for key, value in payload.items():
        if isinstance(value, str):
            result[key] = _clip_text(value)
            continue
        encoded = _canonical(value)
        result[key] = value if len(encoded) <= FIELD_LIMIT else _clip_text(encoded)
    return result


def without_text(payload):
    """A processed event without conversation text: identifiers, names and other short values only."""
    return {key: value for key, value in payload.items()
            if isinstance(value, (bool, int, float)) or value is None
            or (isinstance(value, str) and len(value) <= 200 and key not in TEXT_KEYS)}


TEXT_KEYS = frozenset({"prompt", "user_prompt", "input", "message", "text", "content", "response", "error",
                       "last_assistant_message", "tool_input", "tool_response", "tool_output", "recap", "summary"})


def session_origin(transcript_path, harness="codex"):
    """Backward-compatible wrapper: origin from transcript metadata only."""
    return transcript_origin(harness, transcript_path)


def normalize_event(payload, received_at, harness="codex", correlation_id=None, format=None):
    """Normalize identities without treating cwd or a child session as a thread."""
    harness = canonical_harness(harness)
    format = payload_format(harness, format)
    original = payload
    payload = adapt_payload(payload, harness, format)
    name = _string(payload.get("hook_event_name")) or "unknown"
    agent_id = _string(payload.get("agent_id"))
    is_child = name.startswith("Subagent") or agent_id is not None
    thread_id = _string(payload.get("parent_thread_id")) if is_child else None
    thread_id = thread_id or _string(payload.get("thread_id"))
    if format != "codex":
        thread_id = None  # A Claude session is not a Codex navigation target.
    session_id = (_string(payload.get("parent_session_id")) if is_child else None) or _string(payload.get("session_id"))
    transcript = _path(payload.get("transcript_path"))
    if is_child and format != "claude-code":
        # Codex tool hooks may expose the child's rollout path but keep the
        # parent's session_id. Never register that child path as the parent.
        transcript = None
    source_key = None
    if format != "codex" and session_id:
        source_key = harness + ":session:" + session_id
    elif thread_id:
        source_key = harness + ":thread:" + thread_id
    elif transcript:
        source_key = harness + ":transcript:" + transcript
    elif session_id and payload.get("source") != "fork":
        # Weak fallback is never exported as a verified thread ID or a URL.
        source_key = harness + ":session:" + session_id
    round_id = explicit_round_id(original, harness, format)
    return {
        "harness": harness,
        "event_name": name, "source_key": source_key, "thread_id": thread_id,
        "session_id": session_id, "transcript_path": transcript,
        "turn_id": round_id or correlation_id, "agent_id": agent_id,
        "turn_id_known": round_id is not None,
        "is_child": is_child, "cwd": _path(payload.get("cwd")),
        "occurred_at": _event_time(payload, received_at),
    }


class DeferredEvent(Exception):
    pass


# Tools through which an agent asks the person a question and waits (Claude Code,
# Codex, Cline/Roo, Gemini CLI). Their PostToolUse returns the turn to running.
ASK_TOOLS = frozenset(("AskUserQuestion", "request_user_input", "ask_followup_question", "ask_user"))


class EventStore:
    def __init__(self, data_dir=None, store=None):
        self.data_dir = Path(store.data_dir) if store is not None else data_directory(data_dir)
        self.spool_dir = self.data_dir / "hook-spool"
        self.spool_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._store = store
        self._schema_ready = False

    @property
    def store(self):
        if self._store is None:
            # SQLite's first journal-mode transition can return SQLITE_BUSY
            # immediately even with busy_timeout. Only the background worker
            # initializes SQLite; collection never waits here.
            for attempt in range(8):
                try:
                    self._store = Store(self.data_dir)
                    break
                except sqlite3.OperationalError as error:
                    if "locked" not in str(error).lower() or attempt == 7:
                        raise
                    time.sleep(min(0.01 * (2 ** attempt), 0.2))
        return self._store

    def _schema(self):
        if self._schema_ready:
            return
        connection = self.store._connect()
        try:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS capture_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    raw_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    event_name TEXT NOT NULL,
                    source_key TEXT,
                    session_id TEXT,
                    thread_id TEXT,
                    turn_id TEXT,
                    agent_id TEXT,
                    task_id TEXT,
                    node_id TEXT,
                    received_at TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    processing_state TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS capture_pending ON capture_events(processing_state,sequence);
                CREATE INDEX IF NOT EXISTS capture_by_task ON capture_events(task_id,sequence);
                CREATE TABLE IF NOT EXISTS capture_threads (
                    source_key TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
                    session_id TEXT,
                    thread_id TEXT,
                    transcript_path TEXT,
                    cwd TEXT,
                    runtime_state TEXT NOT NULL DEFAULT 'ready',
                    last_event_at TEXT NOT NULL,
                    active_turn_key TEXT,
                    active_prompt_at TEXT,
                    summary_state TEXT NOT NULL DEFAULT 'not_summarized'
                );
                CREATE INDEX IF NOT EXISTS capture_session ON capture_threads(session_id);
                CREATE TABLE IF NOT EXISTS capture_turns (
                    turn_key TEXT PRIMARY KEY,
                    source_key TEXT NOT NULL REFERENCES capture_threads(source_key) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    prompt TEXT NOT NULL DEFAULT '',
                    response TEXT NOT NULL DEFAULT '',
                    prompt_at TEXT,
                    prompt_sequence INTEGER,
                    state TEXT NOT NULL DEFAULT 'running',
                    state_rank INTEGER NOT NULL DEFAULT 0,
                    last_event_at TEXT NOT NULL,
                    last_event_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS capture_agents (
                    source_key TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    last_event_at TEXT NOT NULL,
                    PRIMARY KEY(source_key,agent_id)
                );
                CREATE TABLE IF NOT EXISTS capture_summary_outbox (
                    event_id TEXT PRIMARY KEY REFERENCES capture_events(event_id),
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    acknowledged_at TEXT
                );
            """)
            connection.execute("BEGIN IMMEDIATE")
            turn_columns = {row["name"] for row in connection.execute("PRAGMA table_info(capture_turns)")}
            if "prompt_at" not in turn_columns:
                connection.execute("ALTER TABLE capture_turns ADD COLUMN prompt_at TEXT")
            if "prompt_sequence" not in turn_columns:
                connection.execute("ALTER TABLE capture_turns ADD COLUMN prompt_sequence INTEGER")
            for table in ("capture_events", "capture_threads"):
                columns = {row["name"] for row in connection.execute("PRAGMA table_info(" + table + ")")}
                if "harness" not in columns:
                    connection.execute("ALTER TABLE " + table + " ADD COLUMN harness TEXT NOT NULL DEFAULT 'codex'")
                if table == "capture_threads" and "session_title" not in columns:
                    connection.execute("ALTER TABLE capture_threads ADD COLUMN session_title TEXT")
                    connection.execute("ALTER TABLE capture_threads ADD COLUMN title_observed_at TEXT")
                if table == "capture_events" and "correlation_id" not in columns:
                    connection.execute("ALTER TABLE capture_events ADD COLUMN correlation_id TEXT")
                if table == "capture_events" and "format" not in columns:
                    connection.execute("ALTER TABLE capture_events ADD COLUMN format TEXT NOT NULL DEFAULT 'codex'")
                    connection.execute("""UPDATE capture_events SET format=CASE harness
                        WHEN 'codex' THEN 'codex' WHEN 'claude-code' THEN 'claude-code'
                        WHEN 'cursor' THEN 'cursor' WHEN 'gemini-cli' THEN 'gemini'
                        ELSE 'generic' END""")
            event_columns = {row["name"] for row in connection.execute("PRAGMA table_info(capture_events)")}
            if "origin" not in event_columns:
                # 'hook' = delivered live by a harness hook; 'import' = read from its session store.
                connection.execute("ALTER TABLE capture_events ADD COLUMN origin TEXT NOT NULL DEFAULT 'hook'")
            connection.execute("CREATE INDEX IF NOT EXISTS capture_session_turn ON capture_events(harness,session_id,turn_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS capture_source_origin ON capture_events(source_key,origin)")
            thread_columns = {row["name"] for row in connection.execute("PRAGMA table_info(capture_threads)")}
            for column, definition in (("auto_title", "TEXT"), ("auto_summary", "TEXT"), ("origin", "TEXT"),
                                       ("visibility", "TEXT NOT NULL DEFAULT 'visible'"),
                                       ("host_recap", "TEXT"), ("host_recap_at", "TEXT"),
                                       ("last_checkpoint_at", "TEXT")):
                if column not in thread_columns:
                    connection.execute("ALTER TABLE capture_threads ADD COLUMN " + column + " " + definition)
            connection.execute("CREATE TABLE IF NOT EXISTS trace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            connection.execute("CREATE INDEX IF NOT EXISTS capture_harness_session ON capture_threads(harness,session_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS capture_harness_transcript ON capture_threads(harness,transcript_path)")
            connection.commit()
        finally:
            connection.close()
        self._migrate()
        self._schema_ready = True

    def _migrated(self, key):
        with self.store._transaction() as connection:
            return connection.execute("SELECT 1 FROM trace_meta WHERE key=?", (key,)).fetchone() is not None

    def _mark(self, key):
        with self.store._transaction(write=True) as connection:
            connection.execute("INSERT OR REPLACE INTO trace_meta VALUES (?,?)", (key, _now()))

    def _migrate(self):
        """One-time upgrades of existing data; each step is idempotent."""
        if not self._migrated("compact_v1"):
            with self.store._transaction() as connection:
                oversized = [row[0] for row in connection.execute(
                    "SELECT event_id FROM capture_events WHERE length(payload_json)>? OR length(raw_json)>?",
                    (FIELD_LIMIT * 2, RAW_LIMIT))]
            if oversized:
                # Keep a consistent copy of the uncompacted evidence once.
                backups = self.data_dir / "backups"
                backups.mkdir(parents=True, exist_ok=True, mode=0o700)
                target = backups / ("task-trace-before-compaction-%s.sqlite3" % time.strftime("%Y%m%d-%H%M%S"))
                source = self.store._connect()
                copy = sqlite3.connect(str(target))
                try:
                    source.backup(copy)
                finally:
                    copy.close()
                    source.close()
                os.chmod(str(target), 0o600)
                for start in range(0, len(oversized), 200):
                    with self.store._transaction(write=True) as connection:
                        for event_id in oversized[start:start + 200]:
                            row = connection.execute("SELECT payload_json,raw_json FROM capture_events WHERE event_id=?", (event_id,)).fetchone()
                            payload = compact_payload(json.loads(row["payload_json"]))
                            raw = row["raw_json"] if len(row["raw_json"]) <= RAW_LIMIT else ""
                            connection.execute("UPDATE capture_events SET payload_json=?,raw_json=? WHERE event_id=?",
                                               (_canonical(payload), raw, event_id))
                connection = self.store._connect()
                try:
                    connection.execute("VACUUM")
                finally:
                    connection.close()
            self._mark("compact_v1")
        if not self._migrated("failed_issue_v4"):
            with self.store._transaction(write=True) as connection:
                connection.execute("""UPDATE capture_events SET processing_state='pending',attempts=0
                    WHERE origin='import' AND event_name='Stop' AND harness='claude-code'
                      AND payload_json NOT LIKE '%Please run /login%' AND turn_id IN (
                      SELECT t.turn_id FROM capture_turns t JOIN capture_threads c ON c.source_key=t.source_key
                      WHERE c.harness='claude-code' AND t.response LIKE 'Login expired%')""")
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('failed_issue_v4',?)", (_now(),))
        if not self._migrated("failed_issue_v3"):
            with self.store._transaction(write=True) as connection:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name='import_files'").fetchone():
                    connection.execute("""DELETE FROM import_files WHERE harness='claude-code' AND path IN (
                        SELECT DISTINCT c.transcript_path FROM capture_threads c JOIN capture_turns t ON t.source_key=c.source_key
                        WHERE c.harness='claude-code' AND t.state<>'failed' AND t.response LIKE '%Please run /login%')""")
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('failed_issue_v3',?)", (_now(),))
        if not self._migrated("capture_summary_v3"):
            # Undescribed turns now show what was asked, not the first words of the reply.
            with self.store._transaction(write=True) as connection:
                for turn in connection.execute("""SELECT t.node_id,t.prompt,t.response,t.state FROM capture_turns t
                        JOIN nodes n ON n.id=t.node_id WHERE n.summary_source='capture'""").fetchall():
                    self._summarize_node(connection, turn["node_id"], turn["prompt"], turn["response"], turn["state"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('capture_summary_v3',?)", (_now(),))
        if not self._migrated("unfold_v2"):
            # Also split folded groups an AI described before seeing their rounds.
            with self.store._transaction(write=True) as connection:
                for row in connection.execute("SELECT id FROM nodes WHERE folded_json<>'[]' AND summary_source<>'manual' AND pinned=0").fetchall():
                    connection.execute("UPDATE nodes SET summary_source='fold' WHERE id=?", (row["id"],))
                    unfold(connection, row["id"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('unfold_v2',?)", (_now(),))
        if not self._migrated("unfold_v1"):
            # Earlier 0.7 builds folded rounds no AI had described yet.
            with self.store._transaction(write=True) as connection:
                for row in connection.execute("SELECT id FROM nodes WHERE summary_source='fold'").fetchall():
                    unfold(connection, row["id"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('unfold_v1',?)", (_now(),))
        if not self._migrated("failed_issue_v1"):
            with self.store._transaction(write=True) as connection:
                connection.execute("""UPDATE nodes SET kind='issue',importance='minor' WHERE kind='progress' AND summary_source='capture'
                    AND id IN (SELECT node_id FROM capture_turns WHERE state='failed')""")
                # Claude Code history imported before 0.7 recorded host errors as replies; re-read those files.
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name='import_files'").fetchone():
                  connection.execute("""DELETE FROM import_files WHERE harness='claude-code' AND path IN (
                    SELECT DISTINCT c.transcript_path FROM capture_threads c JOIN capture_turns t ON t.source_key=c.source_key
                    WHERE c.harness='claude-code' AND t.response LIKE '%Please run /login%')""")
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('failed_issue_v1',?)", (_now(),))
        if not self._migrated("goal_v1"):
            # Earlier versions copied the first request into the goal field.
            with self.store._transaction(write=True) as connection:
                for thread in connection.execute("SELECT source_key FROM capture_threads").fetchall():
                    self._refresh_auto(connection, thread["source_key"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('goal_v1',?)", (_now(),))
        if not self._migrated("codex_fork_v1"):
            # 0.7.0 previews read the last session_meta of a rollout; forked
            # and subagent rollouts then took the parent's id. Restore the
            # file's own identity and origin.
            from origins import codex_origin
            with self.store._transaction(write=True) as connection:
                rows = connection.execute("""SELECT source_key,session_id,transcript_path FROM capture_threads
                    WHERE harness='codex' AND transcript_path IS NOT NULL""").fetchall()
                for row in rows:
                    meta = _first_codex_meta(row["transcript_path"])
                    if not meta:
                        continue
                    own = meta.get("id") or meta.get("session_id")
                    origin = codex_origin(meta)
                    if own and own != row["session_id"]:
                        connection.execute("UPDATE capture_threads SET session_id=?,origin=? WHERE source_key=?",
                                           (own, origin, row["source_key"]))
                        self._refresh_auto(connection, row["source_key"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('codex_fork_v1',?)", (_now(),))
        if not self._migrated("origin_v3b"):
            # 0.7 classifies more automation (host safety reviews, third-party
            # Codex clients, scratch directories); re-derive existing threads once.
            with self.store._transaction(write=True) as connection:
                for thread in connection.execute("SELECT source_key FROM capture_threads").fetchall():
                    self._refresh_auto(connection, thread["source_key"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('origin_v3b',?)", (_now(),))
        if not self._migrated("readable_v2"):
            with self.store._transaction(write=True) as connection:
                rows = connection.execute("""
                    SELECT c.*,t.active_turn_key,t.runtime_state AS thread_state FROM capture_turns c
                    JOIN capture_threads t ON t.source_key=c.source_key""").fetchall()
                for turn in rows:
                    state = turn["state"]
                    if state in ("running", "waiting") and (turn["turn_key"] != turn["active_turn_key"]
                                                            or turn["thread_state"] == "idle"):
                        state = "abandoned"
                    self._summarize_node(connection, turn["node_id"], turn["prompt"], turn["response"], state)
                for thread in connection.execute("SELECT source_key FROM capture_threads").fetchall():
                    self._refresh_auto(connection, thread["source_key"])
                connection.execute("INSERT OR REPLACE INTO trace_meta VALUES ('readable_v2',?)", (_now(),))

    @staticmethod
    def _summarize_node(connection, node_id, prompt, response, state):
        """Rewrite only capture-generated, single-round progress nodes."""
        node = connection.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
        if (not node or node["kind"] != "progress" or node["pinned"] or node["summary_source"] != "capture"
                or connection.execute("SELECT COUNT(*) FROM sources WHERE node_id=?", (node_id,)).fetchone()[0] != 1):
            return
        summary = node_summary(prompt, response, state)
        kind = "issue" if state == "failed" else "progress"
        # A failed round (host error, interrupted request) is minor: repeats fold together.
        importance = "minor" if state == "failed" else node["importance"]
        if (summary, kind, importance) != (node["summary"], node["kind"], node["importance"]):
            connection.execute("UPDATE nodes SET summary=?,kind=?,importance=? WHERE id=?", (summary, kind, importance, node_id))

    @staticmethod
    def _refresh_auto(connection, source_key):
        """Readable defaults that only replace earlier defaults, never AI or user text."""
        thread = connection.execute("SELECT * FROM capture_threads WHERE source_key=?", (source_key,)).fetchone()
        if thread is None:
            return
        task = connection.execute("SELECT * FROM tasks WHERE id=?", (thread["task_id"],)).fetchone()
        turns = connection.execute("""SELECT prompt,response,prompt_at FROM capture_turns WHERE source_key=?
            ORDER BY COALESCE(prompt_at,created_at),created_at""", (source_key,)).fetchall()
        prompts = [turn["prompt"] for turn in turns if turn["prompt"].strip()]
        title = auto_title(prompts, thread["session_title"], thread["cwd"])
        summary = auto_summary(prompts)
        origin = thread["origin"]
        if origin is None and thread["transcript_path"]:
            origin = transcript_origin(thread["harness"], thread["transcript_path"])
            if origin:
                connection.execute("UPDATE capture_threads SET origin=? WHERE source_key=?", (origin, source_key))
        if origin is None and thread["harness"] == "codex" and not thread["transcript_path"] and turns:
            # Interactive Codex sessions always persist a rollout file; a
            # session without one is an ephemeral run (app-server helpers
            # such as title generation, `codex exec --ephemeral`).
            origin = "automated"
        place = path_origin(thread["cwd"], data_directory())
        if (prompts and is_automated(prompts[0])) or origin in ("exec", "subagent", "automated", "internal") or place == "internal":
            visibility = "automated"
        elif place == "scratch" or origin == "scratch":
            visibility = "scratch"
        elif origin == "archived":
            visibility = "archived"
        elif any(turn["prompt"].strip() or turn["response"].strip() or turn["prompt_at"] for turn in turns):
            visibility = "visible"
        else:
            visibility = "empty"
        locks = {row[0] for row in connection.execute("SELECT field FROM trace_field_locks WHERE task_id=?", (task["id"],))}
        changes = {}
        if (task["title_source"] == "ai" and task["title"] != title
                and (task["title"] == thread["auto_title"] or task["title"] == UNTITLED
                     or task["title"].startswith("待归纳任务"))):
            changes["title"] = title
        first = turns[0]["prompt"] if turns else ""
        # The goal is written by AI or the person. The first request is kept
        # separately (auto_summary) and shown labelled as such, not as a goal.
        if ("summary" not in locks and task["summary"] and not task["summarized_at"]
                and task["summary"] in ((thread["auto_summary"] or ""), first[:2000], summary)):
            changes["summary"] = ""
        if "status" not in locks and task["status"] == "已连接":
            changes["status"] = ""
        if changes:
            connection.execute("UPDATE tasks SET " + ",".join(key + "=?" for key in changes) + ",revision=revision+1 WHERE id=?",
                               list(changes.values()) + [task["id"]])
        if (thread["auto_title"], thread["auto_summary"], thread["visibility"]) != (title, summary, visibility):
            connection.execute("UPDATE capture_threads SET auto_title=?,auto_summary=?,visibility=? WHERE source_key=?",
                               (title, summary, visibility, source_key))

    def refresh_auto_fields(self):
        """Re-derive defaults after host metadata such as a session title changes."""
        self._schema()
        with self.store._transaction(write=True) as connection:
            for thread in connection.execute("SELECT source_key FROM capture_threads").fetchall():
                self._refresh_auto(connection, thread["source_key"])

    @contextmanager
    def _correlation(self, payload, harness, format):
        """Persist round boundaries without opening the main database.

        Modern hosts supply a turn/prompt/generation ID. Older or generic input
        can lack turn identity: correlate synchronous deliveries by lifecycle.
        Equal prompts after a completed round are new rounds, while duplicate
        delivery within that round reuses the same key. Late old events with
        no identifier cannot be distinguished from current events.
        """
        normalized = normalize_event(payload, _now(), harness, format=format)
        if (format == "codex" or not normalized["source_key"]
                or normalized["event_name"] not in hook_events(harness, format)):
            yield None
            return
        directory = self.data_dir / "hook-context"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        key = _digest(normalized["source_key"])
        state_path = directory / (key + ".json")
        lock_path = directory / (key + ".lock")
        descriptor = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "a+") as lock:
            deadline = time.monotonic() + 1
            from portable import lock as take_lock
            while not take_lock(lock, blocking=False):
                if time.monotonic() >= deadline:
                    raise TimeoutError("Hook round correlation is busy; retry this delivery.")
                time.sleep(0.005)
            state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
            previous = _canonical(state)
            name = normalized["event_name"]
            explicit = explicit_round_id(payload, harness, format)
            current = state.get("round_id")
            supplied_id = _string(adapt_payload(payload, harness, format).get("event_id"))
            replay_key = ("event:" + (normalized["agent_id"] or "") + ":" + supplied_id if supplied_id else
                          "prompt:" + explicit if name == "UserPromptSubmit" and explicit else None)
            seen = state.get("seen", {})
            if replay_key and replay_key in seen:
                # A replay after Stop must not reopen a closed round or
                # replace the current newer round before DB deduplication.
                yield seen[replay_key]
                return
            if normalized["is_child"]:
                round_id = explicit or current
            elif name == "UserPromptSubmit":
                fingerprint = _digest(_canonical(payload))
                if explicit:
                    round_id = explicit
                elif current and not state.get("closed") and state.get("prompt_hash") == fingerprint:
                    round_id = current
                else:
                    generation = int(state.get("generation", 0)) + 1
                    state["generation"] = generation
                    round_id = "pending:" + harness + ":" + _digest(key + ":" + str(generation))
                state.update(round_id=round_id, prompt_hash=fingerprint, closed=False)
            else:
                round_id = explicit or current
                # A real prompt ID arriving after an old-style prompt can bind
                # its provisional round. A late explicit old ID cannot close
                # the current, newer round.
                if explicit and (not current or (current.startswith("pending:") and not state.get("closed"))):
                    state["round_id"] = explicit
                if name == "SessionEnd" or (name in ("Stop", "StopFailure", "Interrupt") and state.get("round_id") == round_id):
                    state["closed"] = True
            if replay_key:
                seen[replay_key] = round_id
                order = [key for key in state.get("seen_order", list(seen)) if key in seen and key != replay_key]
                order.append(replay_key)
                state["seen_order"] = order[-128:]
                state["seen"] = {key: seen[key] for key in state["seen_order"]}
            yield round_id
            if _canonical(state) != previous:
                temporary = directory / (".tmp-" + uuid.uuid4().hex)
                try:
                    fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as output:
                        output.write(_canonical(state))
                        output.flush()
                        os.fsync(output.fileno())
                    os.replace(str(temporary), str(state_path))
                    from portable import fsync_dir
                    fsync_dir(directory)
                finally:
                    if temporary.exists():
                        temporary.unlink()

    def enqueue(self, payload, raw_json=None, harness="codex", format=None):
        if not isinstance(payload, dict):
            raise ValueError("A hook event must be a JSON object.")
        harness = canonical_harness(harness)
        format = payload_format(harness, format)
        serialized = _canonical(payload)
        if raw_json is None:
            raw_json = serialized
        if not isinstance(raw_json, str) or json.loads(raw_json) != payload:
            raise ValueError("raw_json must contain the supplied hook event.")
        with self._correlation(payload, harness, format) as correlation_id:
            return self._enqueue(payload, raw_json, harness, correlation_id, format)

    def _enqueue(self, payload, raw_json, harness, correlation_id, format):
        serialized = _canonical(payload)
        # Keep the legacy Codex digest so replaying its existing data stays
        # idempotent. Every other harness has a disjoint explicit namespace.
        external_id = _string(adapt_payload(payload, harness, format).get("event_id"))
        identity = serialized if harness == "codex" and format == "codex" else harness + "\0" + format + "\0" + (correlation_id or "") + "\0" + serialized
        if external_id and format != "codex":
            normalized = normalize_event(payload, _now(), harness, format=format)
            source = normalized["source_key"] or ""
            identity = harness + "\0" + source + "\0" + (normalized["agent_id"] or "") + "\0event:" + external_id
        event_id = "hook_" + _digest(identity)
        envelope = {
            "version": 2, "event_id": event_id, "received_at": _now(),
            "harness": harness, "correlation_id": correlation_id, "format": format,
            "raw_json": raw_json, "payload": payload,
        }
        final_path = self.spool_dir / (event_id + ".json")
        temporary_path = self.spool_dir / (".tmp-" + uuid.uuid4().hex)
        duplicate = False
        try:
            descriptor = os.open(str(temporary_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(_canonical(envelope))
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(str(temporary_path), str(final_path))
            except FileExistsError:
                duplicate = True
            temporary_path.unlink()
            from portable import fsync_dir
            fsync_dir(self.spool_dir)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        return {"event_id": event_id, "duplicate": duplicate, "queued": True}

    def ingest(self, items):
        """Store events read from a harness's own session files (no spool, no fsync per event)."""
        self._schema()
        received = _now()
        with self.store._transaction(write=True) as connection:
            for item in items:
                payload = item["payload"]
                normalized = normalize_event(payload, received, item["harness"], None, item["format"])
                connection.execute("""
                    INSERT OR IGNORE INTO capture_events
                    (event_id,raw_json,payload_json,event_name,source_key,session_id,thread_id,
                     turn_id,agent_id,received_at,occurred_at,harness,correlation_id,format,origin) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'import')
                """, (item["event_id"], "", _canonical(payload), normalized["event_name"], normalized["source_key"],
                      normalized["session_id"], normalized["thread_id"], normalized["turn_id"], normalized["agent_id"],
                      received, normalized["occurred_at"], item["harness"], None, item["format"]))
        return len(items)

    def _import_spool(self, limit):
        paths = []
        for path in self.spool_dir.glob("hook_*.json"):
            try:
                paths.append((path.stat().st_mtime_ns, path))
            except FileNotFoundError:
                pass
        for _, path in sorted(paths)[:limit]:
            try:
                envelope = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            payload = compact_payload(envelope["payload"])
            raw_json = envelope["raw_json"] if len(envelope["raw_json"]) <= RAW_LIMIT else ""
            harness = canonical_harness(envelope.get("harness", "codex"))
            format = payload_format(harness, envelope.get("format"))
            normalized = normalize_event(payload, envelope["received_at"], harness, envelope.get("correlation_id"), format)
            with self.store._transaction(write=True) as connection:
                connection.execute("""
                    INSERT OR IGNORE INTO capture_events
                    (event_id,raw_json,payload_json,event_name,source_key,session_id,thread_id,
                     turn_id,agent_id,received_at,occurred_at,harness,correlation_id,format) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (envelope["event_id"], raw_json, _canonical(payload),
                      normalized["event_name"], normalized["source_key"], normalized["session_id"],
                      normalized["thread_id"], normalized["turn_id"], normalized["agent_id"],
                      envelope["received_at"], normalized["occurred_at"], harness, envelope.get("correlation_id"), format))
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _find_thread(connection, normalized):
        if normalized["source_key"].startswith(normalized["harness"] + ":session:"):
            matches = connection.execute("SELECT COUNT(*) FROM capture_threads WHERE harness=? AND session_id=?", (normalized["harness"], normalized["session_id"])).fetchone()[0]
            if matches > 1:
                raise DeferredEvent("Ambiguous session: a thread_id or transcript_path is required.")
        found = connection.execute("SELECT * FROM capture_threads WHERE source_key=?", (normalized["source_key"],)).fetchone()
        if found:
            return found
        if normalized["transcript_path"]:
            rows = connection.execute(
                "SELECT * FROM capture_threads WHERE harness=? AND transcript_path=?", (normalized["harness"], normalized["transcript_path"])
            ).fetchall()
            rows = [row for row in rows if not row["thread_id"] or not normalized["thread_id"] or row["thread_id"] == normalized["thread_id"]]
            if len(rows) == 1:
                return rows[0]
        if normalized["session_id"]:
            rows = connection.execute("SELECT * FROM capture_threads WHERE harness=? AND session_id=?", (normalized["harness"], normalized["session_id"])).fetchall()
            # Session-only events can match only one established source. A new
            # explicit transcript/thread cannot alias another established fork.
            if normalized["thread_id"] or normalized["transcript_path"]:
                rows = [row for row in rows if not row["thread_id"] and not row["transcript_path"]]
            if len(rows) == 1:
                return rows[0]
            if len(rows) > 1:
                raise DeferredEvent("Ambiguous session: a thread_id or transcript_path is required.")
        return None

    def _create_thread(self, connection, event, normalized, payload):
        task_id = "task_" + uuid.uuid4().hex
        timestamp = event["received_at"]
        prompt = payload.get("prompt") if isinstance(payload.get("prompt"), str) else ""
        prompts = [prompt] if prompt.strip() else []
        kept = [] if self._history() == "none" else prompts  # Not even the first request is kept.
        title, summary = auto_title(kept, None, normalized["cwd"]), auto_summary(kept)
        connection.execute(
            "INSERT INTO tasks(id,title,title_source,summary,status,created_at,updated_at) VALUES (?,?,'ai','','',?,?)",
            (task_id, title, timestamp, timestamp),
        )
        connection.execute("""
            INSERT INTO capture_threads(source_key,task_id,session_id,thread_id,transcript_path,cwd,last_event_at,harness,
              auto_title,auto_summary,visibility)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (normalized["source_key"], task_id, normalized["session_id"], normalized["thread_id"],
              normalized["transcript_path"], normalized["cwd"], normalized["occurred_at"], normalized["harness"],
              title, summary, "automated" if prompts and is_automated(prompt) else "empty"))
        return connection.execute("SELECT * FROM capture_threads WHERE task_id=?", (task_id,)).fetchone()

    def _get_turn(self, connection, thread, event, normalized):
        turn_key = "turn_" + _digest(thread["source_key"] + "\0" + normalized["turn_id"])
        turn = connection.execute("SELECT * FROM capture_turns WHERE source_key=? AND turn_id=?",
                                  (thread["source_key"], normalized["turn_id"])).fetchone()
        if turn:
            return turn
        if normalized["turn_id_known"] and thread["active_turn_key"]:
            provisional = connection.execute("SELECT * FROM capture_turns WHERE turn_key=?", (thread["active_turn_key"],)).fetchone()
            if (provisional and provisional["turn_id"].startswith("pending:")
                    and provisional["state_rank"] < 100
                    and normalized["occurred_at"] >= provisional["last_event_at"]
                    and normalized["event_name"] != "UserPromptSubmit"):
                connection.execute("UPDATE capture_turns SET turn_id=? WHERE turn_key=?",
                                   (normalized["turn_id"], provisional["turn_key"]))
                connection.execute("UPDATE sources SET turn_id=? WHERE id=?",
                                   (normalized["turn_id"], provisional["source_id"]))
                return connection.execute("SELECT * FROM capture_turns WHERE turn_key=?", (provisional["turn_key"],)).fetchone()
        node_id = "node_" + uuid.uuid4().hex
        source_id = "source_" + uuid.uuid5(uuid.NAMESPACE_URL, "capture:" + turn_key).hex
        occurred = normalized["occurred_at"]
        # History read later (e.g. turns from before hooks were installed) is
        # placed by when it happened, not when Task Trace learned about it.
        later = connection.execute("SELECT MIN(position) FROM nodes WHERE task_id=? AND created_at>?",
                                   (thread["task_id"], occurred)).fetchone()[0]
        if later is None:
            position = connection.execute(
                "SELECT COALESCE(MAX(position),0)+1 FROM nodes WHERE task_id=?", (thread["task_id"],)
            ).fetchone()[0]
        else:
            position = later
            connection.execute("UPDATE nodes SET position=-(position+1) WHERE task_id=? AND position>=?", (thread["task_id"], later))
            connection.execute("UPDATE nodes SET position=-position WHERE task_id=? AND position<0", (thread["task_id"],))
        connection.execute(
            "INSERT INTO nodes(id,task_id,summary,kind,position,created_at) VALUES (?,?,?,'progress',?,?)",
            (node_id, thread["task_id"], "进行中", position, occurred),
        )
        connection.execute("""
            INSERT INTO sources(id,task_id,node_id,event_key,chat_id,turn_id,excerpt,created_at)
            VALUES (?,?,?,?,?,?,'',?)
        """, (source_id, thread["task_id"], node_id, "capture:" + turn_key,
              normalized["thread_id"] or thread["thread_id"],
              normalized["turn_id"] if normalized["turn_id_known"] else None, occurred))
        connection.execute("""
            INSERT INTO capture_turns(turn_key,source_key,turn_id,node_id,source_id,last_event_at,last_event_id,created_at)
            VALUES (?,?,?,?,?,?,?,?)
        """, (turn_key, thread["source_key"], normalized["turn_id"], node_id, source_id,
              normalized["occurred_at"], event["event_id"], event["received_at"]))
        return connection.execute("SELECT * FROM capture_turns WHERE turn_key=?", (turn_key,)).fetchone()

    def _project(self, connection, event):
        original = json.loads(event["payload_json"])
        payload = adapt_payload(original, event["harness"], event["format"])
        n = normalize_event(original, event["received_at"], event["harness"], event["correlation_id"], event["format"])
        name = n["event_name"]
        from_import = "origin" in event.keys() and event["origin"] == "import"
        # Session files can describe events a host's hooks never send (e.g. a
        # Codex turn that failed); the canonical vocabulary covers them.
        if name not in hook_events(n["harness"], event["format"]) and not (from_import and name in CANONICAL_EVENTS):
            return None, None, False, "Unsupported hook event: " + name
        if not n["source_key"]:
            return None, None, False, "Missing stable source identity; cwd is not a task identity."
        if name.startswith("Subagent") and not n["agent_id"]:
            return None, None, False, "Subagent lifecycle event has no agent_id."
        thread = self._find_thread(connection, n)
        if name not in ("SessionStart", "SessionEnd") and not n["is_child"] and not n["turn_id"]:
            if name == "UserPromptSubmit":
                # This is an internal correlation key, never a claimed Codex turn ID.
                n["turn_id"] = "pending:" + event["event_id"]
            elif thread:
                preceding = connection.execute("""
                    SELECT turn_id FROM capture_turns WHERE source_key=? AND prompt_at IS NOT NULL
                      AND (prompt_at<? OR (prompt_at=? AND prompt_sequence<=?))
                    ORDER BY prompt_at DESC,prompt_sequence DESC LIMIT 1
                """, (thread["source_key"], n["occurred_at"], n["occurred_at"], event["sequence"])).fetchone()
                if preceding:
                    n["turn_id"] = preceding["turn_id"]
            if not n["turn_id"]:
                return None, None, False, "Turn-scoped event has no turn_id or captured active user round."
        if thread is None:
            if n["is_child"]:
                raise DeferredEvent("Parent task has not been captured yet.")
            thread = self._create_thread(connection, event, n, payload)
        task_id = thread["task_id"]
        if n["is_child"]:
            # Child worktrees/transcripts describe the child, not its parent task.
            connection.execute("UPDATE capture_threads SET last_event_at=MAX(last_event_at,?) WHERE source_key=?",
                               (n["occurred_at"], thread["source_key"]))
            agent_state = "completed" if name in ("SubagentStop", "Stop") else "running"
            previous = connection.execute(
                "SELECT state,last_event_at FROM capture_agents WHERE source_key=? AND agent_id=?",
                (thread["source_key"], n["agent_id"]),
            ).fetchone()
            if not previous or (previous["state"] != "completed" and n["occurred_at"] >= previous["last_event_at"]):
                connection.execute("""
                    INSERT INTO capture_agents(source_key,agent_id,state,last_event_at) VALUES (?,?,?,?)
                    ON CONFLICT(source_key,agent_id) DO UPDATE SET state=excluded.state,last_event_at=excluded.last_event_at
                """, (thread["source_key"], n["agent_id"], agent_state, n["occurred_at"]))
            parent_turn = connection.execute("SELECT node_id FROM capture_turns WHERE turn_key=?", (thread["active_turn_key"],)).fetchone()
            self.store._touch(connection, task_id)
            return task_id, parent_turn["node_id"] if parent_turn else None, False, None
        session_title = _string(payload.get("session_title"))
        if session_title and len(session_title) <= 500:
            connection.execute("""UPDATE capture_threads SET session_title=?,title_observed_at=?
                WHERE task_id=? AND (title_observed_at IS NULL OR title_observed_at<=?)""",
                (session_title, n["occurred_at"], task_id, n["occurred_at"]))
        connection.execute("""
            UPDATE capture_threads SET thread_id=COALESCE(thread_id,?),
              transcript_path=COALESCE(transcript_path,?),cwd=COALESCE(?,cwd),
              last_event_at=MAX(last_event_at,?) WHERE source_key=?
        """, (n["thread_id"], n["transcript_path"], n["cwd"], n["occurred_at"], thread["source_key"]))
        origin = _string(payload.get("task_trace_origin"))
        if origin in ORIGINS:
            # A specific classification (exec, automated, scratch…) is never
            # downgraded back to "interactive" by a less informed event.
            connection.execute("""UPDATE capture_threads SET origin=? WHERE source_key=?
                AND (origin IS NULL OR (origin='interactive' AND ?<>'interactive'))""", (origin, thread["source_key"], origin))
        recap = _string(payload.get("task_trace_recap"))
        if recap:
            connection.execute("""UPDATE capture_threads SET host_recap=?,host_recap_at=? WHERE source_key=?
                AND (host_recap_at IS NULL OR host_recap_at<=?)""", (recap[:600], n["occurred_at"], thread["source_key"], n["occurred_at"]))
        if name in ("SessionStart", "SessionEnd"):
            if name == "SessionEnd" and thread["active_turn_key"]:
                # A session that ends mid-round never reports that round's end.
                old = connection.execute("SELECT * FROM capture_turns WHERE turn_key=?", (thread["active_turn_key"],)).fetchone()
                if old and old["state"] in ("running", "waiting"):
                    self._summarize_node(connection, old["node_id"], old["prompt"], old["response"], "abandoned")
            if name == "SessionEnd" or not thread["active_turn_key"]:
                state = "idle" if name == "SessionEnd" else "ready"
                connection.execute("UPDATE capture_threads SET runtime_state=? WHERE task_id=?", (state, task_id))
                self.store._touch(connection, task_id)
            return task_id, None, False, None
        turn = self._get_turn(connection, thread, event, n)
        prompt, response = turn["prompt"], turn["response"]
        imported = event["origin"] == "import" if "origin" in event.keys() else False
        if name == "UserPromptSubmit" and isinstance(payload.get("prompt"), str):
            incoming = payload["prompt"]
            # The same prompt seen through a hook and a session file is one input.
            duplicate = bool(prompt) and (incoming.strip() in prompt or prompt.strip() in incoming)
            if incoming and incoming != prompt and not duplicate:
                prompt = (prompt + "\n\n补充输入：\n" + incoming) if prompt else incoming
        if name == "UserPromptSubmit":
            connection.execute("UPDATE capture_turns SET prompt_at=COALESCE(prompt_at,?),prompt_sequence=COALESCE(prompt_sequence,?) WHERE turn_key=?",
                               (n["occurred_at"], event["sequence"], turn["turn_key"]))
        if name == "Stop" and isinstance(payload.get("last_assistant_message"), str):
            # A session file is the record of truth for its own rounds: its
            # latest reading of a round's ending replaces an earlier one.
            if imported or n["occurred_at"] >= turn["last_event_at"] or turn["state_rank"] < 100:
                response = payload["last_assistant_message"]
        if name == "StopFailure":
            message = payload.get("last_assistant_message") or payload.get("error")
            if isinstance(message, str):
                response = "本轮错误：\n" + message
        if name == "AgentResponse" and isinstance(payload.get("last_assistant_message"), str):
            incoming = payload["last_assistant_message"]
            if incoming and incoming != response:
                response = (response + "\n\n" + incoming) if response else incoming
        history = self._history()
        if history == "none" and name == "UserPromptSubmit" and thread["origin"] is None and is_automated(payload.get("prompt")):
            # Without the text, later checks cannot tell a host's own automation from a person's task.
            connection.execute("UPDATE capture_threads SET origin='automated' WHERE source_key=?", (thread["source_key"],))
        if history != "all":
            response = ""
        if history == "none":
            prompt = ""
        state, rank = {
            "UserPromptSubmit": ("running", 10), "PreToolUse": ("running", 20),
            "PostToolUse": ("running", 20), "PermissionRequest": ("waiting", 20),
            "Stop": ("awaiting_user", 100), "Interrupt": ("interrupted", 110),
            "StopFailure": ("failed", 110),
            "AgentResponse": ("running", 20),
        }.get(name, ("running", 10))
        if name == "PreToolUse" and payload.get("tool_name") in ASK_TOOLS:
            state = "asking"  # The agent put a question to the person and waits for the answer.
        newer = rank > turn["state_rank"] or (rank == turn["state_rank"] and n["occurred_at"] >= turn["last_event_at"])
        if not newer:
            state, rank = turn["state"], turn["state_rank"]
        source = connection.execute("SELECT * FROM sources WHERE id=?", (turn["source_id"],)).fetchone()
        node_id = source["node_id"]
        excerpt = ("用户输入：\n" + prompt if prompt else "") + ("\n\n本轮回复：\n" + response if response else "")
        connection.execute("UPDATE sources SET excerpt=?,chat_id=COALESCE(chat_id,?),is_read=CASE WHEN excerpt<>? THEN 0 ELSE is_read END WHERE id=?",
                           (excerpt, n["thread_id"] or thread["thread_id"], excerpt, turn["source_id"]))
        if payload.get("task_trace_backfill") is True:
            # History from before Task Trace started watching is not news.
            connection.execute("UPDATE sources SET is_read=1 WHERE id=?", (turn["source_id"],))
        node = connection.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
        source_count = connection.execute("SELECT COUNT(*) FROM sources WHERE node_id=?", (node_id,)).fetchone()[0]
        content_changed = excerpt != source["excerpt"] or state != turn["state"]
        if content_changed and source_count == 1:
            self._summarize_node(connection, node_id, prompt, response, state)
        connection.execute("""
            UPDATE capture_turns SET node_id=?,prompt=?,response=?,state=?,state_rank=?,
              last_event_at=MAX(last_event_at,?),last_event_id=? WHERE turn_key=?
        """, (node_id, prompt, response, state, rank, n["occurred_at"], event["event_id"], turn["turn_key"]))
        is_active = thread["active_turn_key"] in (None, turn["turn_key"])
        if name == "UserPromptSubmit" and (thread["active_prompt_at"] is None or n["occurred_at"] >= thread["active_prompt_at"]):
            is_active = True
            connection.execute("UPDATE capture_threads SET active_prompt_at=? WHERE task_id=?", (n["occurred_at"], task_id))
        if is_active:
            previous = thread["active_turn_key"]
            if previous and previous != turn["turn_key"]:
                old = connection.execute("SELECT * FROM capture_turns WHERE turn_key=?", (previous,)).fetchone()
                if old and old["state"] in ("running", "waiting"):
                    self._summarize_node(connection, old["node_id"], old["prompt"], old["response"], "abandoned")
            connection.execute("UPDATE capture_threads SET active_turn_key=?,runtime_state=? WHERE task_id=?", (turn["turn_key"], state, task_id))
        if name in ("UserPromptSubmit", "Stop", "StopFailure", "Interrupt", "AgentResponse"):
            self._refresh_auto(connection, thread["source_key"])
        if name == "PreToolUse" and not imported:
            command = checkpoint_command(payload, self.data_dir)
            if command is not None:
                self._apply_checkpoint(connection, task_id, thread, n, node_id, command)
        if name == "Stop":
            connection.execute("UPDATE capture_threads SET summary_state='not_summarized' WHERE task_id=?", (task_id,))
            connection.execute("INSERT OR IGNORE INTO capture_summary_outbox(event_id,task_id,created_at) VALUES (?,?,?)",
                               (event["event_id"], task_id, event["received_at"]))
            fold(connection, task_id)
        self.store._touch(connection, task_id)
        return task_id, node_id, name == "Stop", None

    def _apply_checkpoint(self, connection, task_id, thread, n, node_id, command):
        """A checkpoint arrives as the AI's own tool call; the hook sees it first."""
        from settings import read_settings
        try:
            ai = read_settings(self.data_dir)["ai"]
        except Exception:
            ai = {"enabled": True, "title_mode": "ai"}
        title_mode = ai.get("title_mode", "ai")
        if not ai.get("enabled", True):
            # The person turned AI upkeep off; the AI may still remember the
            # command from earlier turns. Record the skip, change nothing.
            connection.execute("""INSERT OR IGNORE INTO trace_checkpoints(id,task_id,digest,via,harness,session_id,turn_id,
                payload_json,outcome,errors_json,created_at,delta_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("checkpoint_" + uuid.uuid4().hex, task_id, "disabled:" + uuid.uuid4().hex, "hook", n["harness"], n["session_id"],
                 n["turn_id"], "{}", "disabled", "[]", _now(), checkpoint_digest(command.get("delta") or {})))
            return
        if command.get("error"):
            connection.execute("""INSERT OR IGNORE INTO trace_checkpoints(id,task_id,digest,via,harness,session_id,turn_id,
                payload_json,outcome,errors_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                ("checkpoint_" + uuid.uuid4().hex, task_id, "error:" + uuid.uuid4().hex, "hook", n["harness"], n["session_id"],
                 n["turn_id"], "{}", "rejected", json.dumps([command["error"]], ensure_ascii=False), _now()))
            return
        result = apply_checkpoint(connection, self.store, task_id, command["delta"], "hook", n["harness"],
                                  n["session_id"], n["turn_id"], current_node=node_id, title_mode=title_mode)
        if result["outcome"] == "applied":
            connection.execute("UPDATE capture_threads SET last_checkpoint_at=? WHERE task_id=?", (_now(), task_id))

    def _history(self):
        """What to keep of each turn's text: prompts, all or none (Settings)."""
        from settings import read_settings
        try:
            return read_settings(self.data_dir)["capture"]["history"]
        except (OSError, ValueError):
            return "prompts"

    def process_pending(self, limit=100):
        self._schema()
        limit = max(1, min(int(limit), 10000))
        self._import_spool(limit)
        with self.store._transaction() as connection:
            candidates = connection.execute("""
                SELECT event_id FROM capture_events
                WHERE processing_state IN ('pending','deferred','failed') AND attempts<5
                ORDER BY occurred_at,
                  CASE WHEN event_name='SessionStart' THEN 0 WHEN event_name='UserPromptSubmit' THEN 1 ELSE 2 END,
                  sequence LIMIT ?
            """, (limit,)).fetchall()
        result = {"processed": 0, "failed": 0, "deferred": 0, "task_ids": [], "completed_task_ids": [], "event_ids": []}
        for candidate in candidates:
            event_id = candidate["event_id"]
            try:
                with self.store._transaction(write=True) as connection:
                    event = connection.execute("SELECT * FROM capture_events WHERE event_id=?", (event_id,)).fetchone()
                    if event["processing_state"] in ("processed", "ignored"):
                        continue
                    task_id, node_id, completed, ignored = self._project(connection, event)
                    if self._history() != "all":
                        connection.execute("UPDATE capture_events SET payload_json=?,raw_json='' WHERE event_id=?",
                                           (_canonical(without_text(json.loads(event["payload_json"]))), event_id))
                    connection.execute("""
                        UPDATE capture_events SET task_id=?,node_id=?,processing_state=?,error=?,attempts=attempts+1
                        WHERE event_id=?
                    """, (task_id, node_id, "ignored" if ignored else "processed", ignored, event_id))
                result["processed"] += 1
                result["event_ids"].append(event_id)
                if task_id and task_id not in result["task_ids"]:
                    result["task_ids"].append(task_id)
                if completed and task_id not in result["completed_task_ids"]:
                    result["completed_task_ids"].append(task_id)
            except DeferredEvent as error:
                with self.store._transaction(write=True) as connection:
                    connection.execute("UPDATE capture_events SET processing_state='deferred',error=? WHERE event_id=?", (str(error), event_id))
                result["deferred"] += 1
            except Exception as error:
                with self.store._transaction(write=True) as connection:
                    connection.execute("UPDATE capture_events SET processing_state='failed',error=?,attempts=attempts+1 WHERE event_id=?", (str(error), event_id))
                result["failed"] += 1
        return result

    def list_events(self, task_id=None, limit=100):
        self._schema()
        with self.store._transaction() as connection:
            query = "SELECT * FROM capture_events"
            values = []
            if task_id is not None:
                query += " WHERE task_id=?"
                values.append(task_id)
            query += " ORDER BY sequence DESC LIMIT ?"
            values.append(max(1, min(int(limit), 10000)))
            result = []
            for row in connection.execute(query, values):
                item = dict(row)
                item["payload"] = json.loads(item.pop("payload_json"))
                item["id"] = item["event_id"]
                result.append(item)
            return result

    def stats(self):
        self._schema()
        with self.store._transaction() as connection:
            row = connection.execute("""
                SELECT COUNT(*) AS received_count,
                  SUM(CASE WHEN processing_state IN ('pending','deferred','failed') THEN 1 ELSE 0 END) AS pending_count,
                  MAX(received_at) AS last_event_at,COUNT(DISTINCT event_name) AS hook_count
                FROM capture_events
            """).fetchone()
        queued = len(list(self.spool_dir.glob("hook_*.json")))
        result = dict(row)
        result["received_count"] += queued
        result["pending_count"] = (result["pending_count"] or 0) + queued
        result["spool_count"] = queued
        return result

    # A round with no new event for this long is shown as idle: the host was
    # closed or the turn died without reporting its end.
    STALE_SECONDS = 20 * 60

    def last_hook_events(self):
        """Per harness, when a hook last delivered an event: proof the hooks are really running."""
        self._schema()
        with self.store._transaction() as connection:
            rows = connection.execute("""SELECT t.harness AS harness, MAX(e.received_at) AS last FROM capture_events e
                JOIN capture_threads t USING(source_key) WHERE e.origin='hook' GROUP BY t.harness""").fetchall()
        return {row["harness"]: row["last"] for row in rows if row["harness"]}

    def task_runtime(self):
        self._schema()
        with self.store._transaction() as connection:
            rows = connection.execute("""
                SELECT t.*,(SELECT COUNT(*) FROM capture_agents a WHERE a.source_key=t.source_key AND a.state='running') AS active_subagents,
                  EXISTS(SELECT 1 FROM capture_events e WHERE e.source_key=t.source_key AND e.origin='hook') AS hook_events
                FROM capture_threads t
            """).fetchall()
        now = datetime.datetime.now(datetime.timezone.utc)
        result = {}
        for row in rows:
            item = {key: row[key] for key in (
                "runtime_state", "last_event_at", "source_key", "thread_id", "session_id",
                "summary_state", "active_subagents", "cwd", "harness", "session_title", "visibility",
                "origin", "transcript_path", "host_recap", "host_recap_at", "last_checkpoint_at",
            )}
            item["first_request"] = row["auto_summary"] or ""
            item["live_capture"] = row["hook_events"] > 0
            if item["runtime_state"] == "running":
                try:
                    last = datetime.datetime.fromisoformat(item["last_event_at"])
                    if (now - last).total_seconds() > self.STALE_SECONDS:
                        item["runtime_state"] = "stale"
                except (TypeError, ValueError):
                    pass
            result[row["task_id"]] = item
        return result

    def pending_summaries(self, limit=100):
        """Durable outbox; the service queues a summary job before acknowledging."""
        self._schema()
        with self.store._transaction() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT task_id,event_id FROM capture_summary_outbox WHERE acknowledged_at IS NULL ORDER BY created_at,event_id LIMIT ?",
                (max(1, min(int(limit), 10000)),),
            )]

    def acknowledge_summary(self, event_id):
        self._schema()
        with self.store._transaction(write=True) as connection:
            cursor = connection.execute(
                "UPDATE capture_summary_outbox SET acknowledged_at=? WHERE event_id=? AND acknowledged_at IS NULL",
                (_now(), event_id),
            )
            return cursor.rowcount > 0
