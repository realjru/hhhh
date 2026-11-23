"""Transactional local storage for Task Trace (Python 3.9+, standard library)."""

import contextlib
import datetime
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid


class StoreError(ValueError):
    """A readable, actionable tool error."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def _text(value, name, required=False):
    if not isinstance(value, str):
        raise StoreError("%s must be a string." % name)
    if required and not value.strip():
        raise StoreError("%s must not be empty." % name)
    return value


def _boolean(value, name):
    if not isinstance(value, bool):
        raise StoreError("%s must be true or false." % name)
    return value


def merge_place(connection, task_id, decision_ids):
    """(node_id, created_at) where a merged decision sits: at the latest of the decisions it merges."""
    marks = ",".join("?" * len(decision_ids))
    rows = connection.execute("""SELECT d.node_id,d.created_at,n.id AS present FROM trace_decisions d
        LEFT JOIN nodes n ON n.id=d.node_id AND n.deleted_at IS NULL
        WHERE d.task_id=? AND d.id IN (%s) ORDER BY d.created_at DESC,d.position DESC""" % marks, [task_id] + list(decision_ids)).fetchall()
    if not rows:
        return None, None
    anchored = next((row for row in rows if row["present"]), None)
    latest = anchored or rows[0]
    return (latest["node_id"] if anchored else None), latest["created_at"]


class TaskTraceStore:
    def __init__(self, data_dir=None):
        directory = data_dir or os.environ.get("TASK_TRACE_DATA_DIR")
        if directory is None:
            from portable import default_data_dir
            directory = default_data_dir()
        self.data_dir = Path(directory).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "task-trace.sqlite3"
        connection = self._connect()
        try:
            # The first WAL transition can return SQLITE_BUSY at once, without
            # honouring busy_timeout, when several processes open together.
            for attempt in range(40):
                try:
                    connection.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as error:
                    if "locked" not in str(error).lower() or attempt == 39:
                        raise
                    time.sleep(0.05)
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_source TEXT NOT NULL CHECK(title_source IN ('ai', 'user')),
                    tag TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1)),
                    suggestion_title TEXT,
                    suggestion_reason TEXT,
                    revision INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS nodes (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    summary TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('progress', 'decision', 'milestone')),
                    pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1)),
                    position INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(task_id, position)
                );
                CREATE TABLE IF NOT EXISTS sources (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
                    event_key TEXT NOT NULL,
                    chat_id TEXT,
                    turn_id TEXT,
                    url TEXT,
                    excerpt TEXT NOT NULL,
                    is_read INTEGER NOT NULL DEFAULT 0 CHECK(is_read IN (0, 1)),
                    created_at TEXT NOT NULL,
                    UNIQUE(task_id, event_key)
                );
                CREATE INDEX IF NOT EXISTS nodes_task ON nodes(task_id, position);
                CREATE INDEX IF NOT EXISTS sources_node ON sources(node_id, sequence);
                CREATE INDEX IF NOT EXISTS sources_unread ON sources(task_id, is_read);
                CREATE TABLE IF NOT EXISTS trace_decisions (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    statement TEXT NOT NULL, rationale TEXT NOT NULL, alternatives_json TEXT NOT NULL,
                    evidence_json TEXT NOT NULL, supersedes_json TEXT NOT NULL, superseded_by TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS trace_decisions_task ON trace_decisions(task_id,created_at,id);
                CREATE TABLE IF NOT EXISTS trace_work_items (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    text TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('todo','doing','blocked','done')),
                    evidence_json TEXT NOT NULL, reopen_reason TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trace_field_locks (
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    field TEXT NOT NULL, PRIMARY KEY(task_id,field)
                );
                CREATE TABLE IF NOT EXISTS trace_submissions (
                    token TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    harness TEXT NOT NULL,session_id TEXT NOT NULL,turn_id TEXT,
                    baseline_json TEXT NOT NULL,context_json TEXT NOT NULL,
                    created_at REAL NOT NULL,expires_at REAL NOT NULL,
                    applied_hash TEXT,applied_at TEXT
                );
            """)
            # Serialize additive migration across the service and MCP processes.
            # Existing task content/revisions and node pins are left untouched.
            connection.execute("BEGIN IMMEDIATE")
            if "pinned" not in {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}:
                connection.execute("ALTER TABLE tasks ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1))")
            if "visibility" not in {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}:
                connection.execute("ALTER TABLE tasks ADD COLUMN visibility TEXT NOT NULL DEFAULT 'auto' CHECK(visibility IN ('auto','shown','hidden'))")
            if "summary_source" not in {row["name"] for row in connection.execute("PRAGMA table_info(nodes)")}:
                connection.execute("ALTER TABLE nodes ADD COLUMN summary_source TEXT NOT NULL DEFAULT 'capture'")
            if "position" not in {row["name"] for row in connection.execute("PRAGMA table_info(trace_decisions)")}:
                connection.execute("ALTER TABLE trace_decisions ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
                connection.execute("UPDATE trace_decisions SET position=rowid")
            connection.execute("CREATE INDEX IF NOT EXISTS tasks_pinned_updated ON tasks(pinned DESC, updated_at DESC, id)")
            if connection.execute("PRAGMA user_version").fetchone()[0] < 2:
                connection.execute("PRAGMA user_version=2")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        self._migrate_v3()

    # Trace record kinds and work states introduced by schema v3. The old
    # CHECK constraints cannot be altered in place, so v3 rebuilds two tables
    # once, after a full backup, without changing any row identity.
    NODE_KINDS = ("progress", "decision", "milestone", "pivot", "issue")
    WORK_STATES = ("todo", "doing", "blocked", "done", "dropped", "paused")

    def _migrate_v3(self):
        self._migrate_v3_schema()
        self._migrate_phases()
        self._migrate_deleted()
        connection = self._connect()
        try:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(trace_checkpoints)")}
            if columns and "delta_digest" not in columns:
                connection.execute("BEGIN IMMEDIATE")
                if "delta_digest" not in {row["name"] for row in connection.execute("PRAGMA table_info(trace_checkpoints)")}:
                    connection.execute("ALTER TABLE trace_checkpoints ADD COLUMN delta_digest TEXT")
                    connection.execute("UPDATE trace_checkpoints SET delta_digest=digest")
                    connection.execute("CREATE INDEX IF NOT EXISTS trace_checkpoints_session ON trace_checkpoints(session_id,delta_digest)")
                connection.commit()
        finally:
            connection.close()

    def _migrate_phases(self):
        """Steps can be grouped into phases (a finished sub-goal collapses to one line). Additive only."""
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS trace_phases (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                title TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('active','done')),
                summary_source TEXT NOT NULL DEFAULT 'ai', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            if "phase_id" not in {row["name"] for row in connection.execute("PRAGMA table_info(nodes)")}:
                connection.execute("ALTER TABLE nodes ADD COLUMN phase_id TEXT")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _migrate_deleted(self):
        """User deletions are soft: rows keep their data with deleted_at set. Additive only."""
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            for table in ("tasks", "nodes", "trace_decisions", "trace_work_items"):
                if "deleted_at" not in {row["name"] for row in connection.execute("PRAGMA table_info(%s)" % table)}:
                    connection.execute("ALTER TABLE %s ADD COLUMN deleted_at TEXT" % table)
            # When the AI last reviewed the whole card, and who the next step is waiting on.
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
            if "last_review_at" not in columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN last_review_at TEXT")
            if "next_owner" not in columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN next_owner TEXT")
            # The task's major stages, oldest first (the last is current): [{"title", "started_at"}].
            if "stages_json" not in columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN stages_json TEXT NOT NULL DEFAULT '[]'")
            # A "why" that only said who decided ("用户要求") carried no reason; basis already records it.
            connection.execute("UPDATE trace_decisions SET rationale='' WHERE trim(rationale) IN "
                               "('用户要求','用户要求。','用户决定','用户指定','the user asked','user request','user requested')")
            # Working agreements (how to work: testing, tools) are kept apart from product decisions.
            if "category" not in {row["name"] for row in connection.execute("PRAGMA table_info(trace_decisions)")}:
                connection.execute("ALTER TABLE trace_decisions ADD COLUMN category TEXT NOT NULL DEFAULT 'product'")
            # Same-topic decisions folded into one (not a changed mind): hidden from the path, listed under the
            # decision they were merged into. Earlier merges are recognized as one decision replacing several.
            if "merged" not in {row["name"] for row in connection.execute("PRAGMA table_info(trace_decisions)")}:
                connection.execute("ALTER TABLE trace_decisions ADD COLUMN merged INTEGER NOT NULL DEFAULT 0")
                for topic in connection.execute("SELECT id,task_id,supersedes_json FROM trace_decisions").fetchall():
                    merged = json.loads(topic["supersedes_json"] or "[]")
                    if len(merged) < 2:
                        continue
                    marks = ",".join("?" * len(merged))
                    connection.execute("UPDATE trace_decisions SET merged=1 WHERE task_id=? AND superseded_by=? AND id IN (%s)" % marks,
                                       [topic["task_id"], topic["id"]] + merged)
                    connection.execute("UPDATE trace_decisions SET node_id=?,created_at=? WHERE id=?",
                                       merge_place(connection, topic["task_id"], merged) + (topic["id"],))
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _migrate_v3_schema(self):
        connection = self._connect()
        try:
            def needed():
                tables = {row[0]: row[1] or "" for row in connection.execute(
                    "SELECT name,sql FROM sqlite_master WHERE type='table'")}
                task_columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
                decision_columns = {row["name"] for row in connection.execute("PRAGMA table_info(trace_decisions)")}
                return ("'pivot'" not in tables.get("nodes", "") or "'paused'" not in tables.get("trace_work_items", "")
                        or "next_step" not in task_columns or "basis" not in decision_columns
                        or "trace_checkpoints" not in tables)
            if not needed():
                return
            has_rows = connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] > 0
            if has_rows:
                backups = self.data_dir / "backups"
                backups.mkdir(parents=True, exist_ok=True, mode=0o700)
                target = backups / ("before-schema-v3-%s.sqlite3" % time.strftime("%Y%m%d-%H%M%S"))
                if not target.exists():
                    copy = sqlite3.connect(str(target))
                    try:
                        connection.backup(copy)
                    finally:
                        copy.close()
                    os.chmod(str(target), 0o600)
            # Rebuilding a referenced table must not cascade into sources.
            connection.execute("PRAGMA foreign_keys=OFF")
            connection.execute("BEGIN IMMEDIATE")
            try:
                if needed():
                    self._apply_v3(connection)
                    problems = connection.execute("PRAGMA foreign_key_check").fetchall()
                    if problems:
                        raise StoreError("Schema v3 migration found inconsistent references; nothing was changed.")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        finally:
            connection.close()

    @staticmethod
    def _apply_v3(connection):
        tables = {row[0]: row[1] or "" for row in connection.execute("SELECT name,sql FROM sqlite_master WHERE type='table'")}
        node_columns = {row["name"] for row in connection.execute("PRAGMA table_info(nodes)")}
        if "'pivot'" not in tables["nodes"]:
            connection.execute("""CREATE TABLE nodes_v3 (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                summary TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('progress','decision','milestone','pivot','issue')),
                pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1)),
                position INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                summary_source TEXT NOT NULL DEFAULT 'capture',
                importance TEXT NOT NULL DEFAULT 'normal',
                summarized_at TEXT,
                folded_json TEXT NOT NULL DEFAULT '[]',
                UNIQUE(task_id, position))""")
            source = "summary_source" if "summary_source" in node_columns else "'capture'"
            connection.execute("""INSERT INTO nodes_v3(id,task_id,summary,kind,pinned,position,created_at,summary_source,importance,summarized_at)
                SELECT id,task_id,summary,kind,pinned,position,created_at,""" + source + """,
                  CASE WHEN kind IN ('decision','milestone') THEN 'key' ELSE 'normal' END,
                  CASE WHEN """ + source + """ IN ('ai','manual') THEN created_at END FROM nodes""")
            connection.execute("DROP TABLE nodes")
            connection.execute("ALTER TABLE nodes_v3 RENAME TO nodes")
            connection.execute("CREATE INDEX IF NOT EXISTS nodes_task ON nodes(task_id, position)")
        if "'paused'" not in tables["trace_work_items"]:
            # 'paused' = set aside on purpose (e.g. the session moved to another
            # topic), distinct from 'dropped' = no longer needed.
            connection.execute("""CREATE TABLE trace_work_items_v3 (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('todo','doing','blocked','done','dropped','paused')),
                evidence_json TEXT NOT NULL, reopen_reason TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                basis TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
                node_id TEXT, position INTEGER NOT NULL DEFAULT 0)""")
            existing = {row["name"] for row in connection.execute("PRAGMA table_info(trace_work_items)")}
            extra = [c for c in ("basis", "note", "node_id") if c in existing]
            position = "position" if "position" in existing else "rowid"
            columns = "id,task_id,text,state,evidence_json,reopen_reason,created_at,updated_at" + "".join("," + c for c in extra)
            connection.execute("INSERT INTO trace_work_items_v3(" + columns + ",position) SELECT " + columns + "," + position + " FROM trace_work_items")
            connection.execute("DROP TABLE trace_work_items")
            connection.execute("ALTER TABLE trace_work_items_v3 RENAME TO trace_work_items")
        connection.execute("CREATE INDEX IF NOT EXISTS trace_work_task ON trace_work_items(task_id, position)")
        task_columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
        for column, definition in (("next_step", "TEXT NOT NULL DEFAULT ''"), ("ai_title", "TEXT"),
                                   ("ai_suggestions_json", "TEXT NOT NULL DEFAULT '{}'"),
                                   ("summarized_at", "TEXT")):
            if column not in task_columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN " + column + " " + definition)
        decision_columns = {row["name"] for row in connection.execute("PRAGMA table_info(trace_decisions)")}
        for column, definition in (("basis", "TEXT NOT NULL DEFAULT ''"), ("node_id", "TEXT"),
                                   ("revoked_reason", "TEXT NOT NULL DEFAULT ''"),
                                   ("refines_json", "TEXT NOT NULL DEFAULT '[]'")):
            if column not in decision_columns:
                connection.execute("ALTER TABLE trace_decisions ADD COLUMN " + column + " " + definition)
        connection.execute("""CREATE TABLE IF NOT EXISTS trace_checkpoints (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            digest TEXT NOT NULL, via TEXT NOT NULL, harness TEXT, session_id TEXT, turn_id TEXT,
            payload_json TEXT NOT NULL, outcome TEXT NOT NULL, errors_json TEXT NOT NULL DEFAULT '[]',
            changes_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL,
            UNIQUE(task_id, digest))""")
        connection.execute("CREATE INDEX IF NOT EXISTS trace_checkpoints_digest ON trace_checkpoints(digest)")
        # Titles that differ from the capture default were written by an AI
        # checkpoint; keep them as the AI name so display modes can switch.
        if "capture_threads" in tables:
            connection.execute("""UPDATE tasks SET ai_title=title WHERE ai_title IS NULL AND title_source='ai'
                AND id IN (SELECT task_id FROM capture_threads c WHERE c.auto_title IS NOT NULL AND c.auto_title<>tasks.title)
                AND title NOT LIKE '待归纳任务%'""")
        connection.execute("PRAGMA user_version=4")

    def _connect(self):
        connection = sqlite3.connect(str(self.db_path), timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=15000")
        return connection

    @contextlib.contextmanager
    def _transaction(self, write=False):
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _task_row(connection, task_id):
        _text(task_id, "task_id", required=True)
        row = connection.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise StoreError("Task not found: %s" % task_id)
        return row

    @staticmethod
    def _touch(connection, task_id):
        connection.execute(
            "UPDATE tasks SET revision=revision+1, updated_at=? WHERE id=?",
            (_now(), task_id),
        )

    def _full_task(self, connection, task_id):
        row = self._task_row(connection, task_id)
        task = {key: row[key] for key in (
            "id", "title", "title_source", "tag", "summary", "status", "notes",
            "revision", "created_at", "updated_at", "visibility", "next_step", "ai_title", "summarized_at",
        )}
        task["last_review_at"] = row["last_review_at"] if "last_review_at" in row.keys() else None
        task["next_owner"] = row["next_owner"] if "next_owner" in row.keys() else None
        task["stages"] = json.loads(row["stages_json"] or "[]") if "stages_json" in row.keys() else []
        task["pinned"] = bool(row["pinned"])
        task["topic_suggestion"] = (
            {"title": row["suggestion_title"], "reason": row["suggestion_reason"]}
            if row["suggestion_title"] is not None else None
        )
        try:
            task["ai_suggestions"] = json.loads(row["ai_suggestions_json"] or "{}")
        except ValueError:
            task["ai_suggestions"] = {}
        task["nodes"] = []
        by_id = {}
        for node_row in connection.execute(
            "SELECT * FROM nodes WHERE task_id=? AND deleted_at IS NULL ORDER BY position", (task_id,)
        ):
            node = {key: node_row[key] for key in ("id", "summary", "kind", "created_at", "importance", "summarized_at")}
            node["folded"] = json.loads(node_row["folded_json"] or "[]")
            node["phase_id"] = node_row["phase_id"] if "phase_id" in node_row.keys() else None
            node["summary_source"] = node_row["summary_source"]
            node["pinned"] = bool(node_row["pinned"])
            node["sources"] = []
            task["nodes"].append(node)
            by_id[node["id"]] = node
        task["unread_count"] = 0
        for source_row in connection.execute(
            "SELECT * FROM sources WHERE task_id=? ORDER BY sequence", (task_id,)
        ):
            source = {key: source_row[key] for key in (
                "id", "event_key", "chat_id", "turn_id", "url", "excerpt", "created_at",
            )}
            source["read"] = bool(source_row["is_read"])
            if source_row["node_id"] not in by_id:
                continue  # Its trace point was deleted.
            by_id[source_row["node_id"]]["sources"].append(source)
            if not source["read"]:
                task["unread_count"] += 1
        task["decisions"] = []
        for decision in connection.execute("SELECT * FROM trace_decisions WHERE task_id=? AND deleted_at IS NULL ORDER BY created_at,position,id", (task_id,)):
            item = {key: decision[key] for key in ("id", "statement", "rationale", "superseded_by", "created_at",
                                                   "updated_at", "position", "basis", "node_id", "revoked_reason")}
            item["category"] = decision["category"] if "category" in decision.keys() else "product"
            item["merged"] = bool(decision["merged"]) if "merged" in decision.keys() else False
            for key in ("alternatives", "evidence", "supersedes", "refines"):
                item[key] = json.loads(decision[key + "_json"])
            item["status"] = ("superseded" if item["superseded_by"] else
                              "revoked" if item["revoked_reason"] else "accepted")
            task["decisions"].append(item)
        task["work_items"] = []
        for work in connection.execute("SELECT * FROM trace_work_items WHERE task_id=? AND deleted_at IS NULL ORDER BY position,created_at,id", (task_id,)):
            item = {key: work[key] for key in ("id", "text", "state", "reopen_reason", "created_at", "updated_at",
                                               "basis", "note", "node_id")}
            item["evidence"] = json.loads(work["evidence_json"])
            task["work_items"].append(item)
        task["manual_fields"] = [row[0] for row in connection.execute("SELECT field FROM trace_field_locks WHERE task_id=? ORDER BY field", (task_id,))]
        try:
            task["phases"] = [dict(row) for row in connection.execute(
                "SELECT id,title,state,summary_source,created_at,updated_at FROM trace_phases WHERE task_id=? ORDER BY created_at,id", (task_id,))]
        except sqlite3.OperationalError:
            task["phases"] = []
        return task

    def task_create(self, title, tag="", summary="", status=""):
        for name, value in (("title", title), ("tag", tag), ("summary", summary), ("status", status)):
            _text(value, name, required=(name == "title"))
        task_id = "task_" + uuid.uuid4().hex
        timestamp = _now()
        with self._transaction(write=True) as connection:
            connection.execute(
                """INSERT INTO tasks
                   (id,title,title_source,tag,summary,status,created_at,updated_at)
                   VALUES (?,?,'ai',?,?,?,?,?)""",
                (task_id, title, tag, summary, status, timestamp, timestamp),
            )
            return {"task": self._full_task(connection, task_id)}

    def task_list(self):
        with self._transaction() as connection:
            rows = connection.execute("""
                SELECT t.id,t.title,t.title_source,t.tag,t.summary,t.status,t.revision,
                       t.created_at,t.updated_at,t.pinned,t.visibility,t.ai_title,t.next_step,t.summarized_at,t.next_owner,
                       (SELECT COUNT(*) FROM trace_work_items w WHERE w.task_id=t.id AND w.deleted_at IS NULL
                            AND w.state IN ('todo','doing','blocked')) AS open_work_count,
                       (SELECT COUNT(*) FROM sources s JOIN nodes n ON n.id=s.node_id
                            WHERE s.task_id=t.id AND s.is_read=0 AND n.deleted_at IS NULL) AS unread_count,
                       (SELECT COUNT(*) FROM nodes n WHERE n.task_id=t.id AND n.deleted_at IS NULL) AS node_count,
                       (SELECT n.summary FROM nodes n WHERE n.task_id=t.id AND n.deleted_at IS NULL
                            ORDER BY n.position DESC LIMIT 1) AS headline
                FROM tasks t WHERE t.deleted_at IS NULL ORDER BY t.pinned DESC, t.updated_at DESC, t.id
            """).fetchall()
            return {"tasks": [dict(row, pinned=bool(row["pinned"])) for row in rows]}

    def task_get(self, task_id):
        with self._transaction() as connection:
            return {"task": self._full_task(connection, task_id)}

    def task_pin(self, task_id, pinned):
        """Persist the user's task-list preference independently of node pins."""
        _boolean(pinned, "pinned")
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if bool(row["pinned"]) != pinned:
                connection.execute("UPDATE tasks SET pinned=? WHERE id=?", (int(pinned), task_id))
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_set_visibility(self, task_id, visibility):
        """User choice to hide or keep a task; 'auto' follows capture classification."""
        if visibility not in ("auto", "shown", "hidden"):
            raise StoreError("visibility must be auto, shown, or hidden.")
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if row["visibility"] != visibility:
                connection.execute("UPDATE tasks SET visibility=?,revision=revision+1 WHERE id=?", (visibility, task_id))
            return {"task": self._full_task(connection, task_id)}

    LOCKABLE = ("summary", "status", "next_step")

    def task_update(self, task_id, **changes):
        allowed = {"title", "tag", "summary", "status", "notes", "next_step"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoreError("Unknown task fields: %s" % ", ".join(sorted(unknown)))
        for key, value in changes.items():
            _text(value, key, required=(key == "title"))
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            changed = {key: value for key, value in changes.items() if value != row[key]}
            for field in self.LOCKABLE:
                if field in changes:
                    connection.execute("INSERT OR IGNORE INTO trace_field_locks VALUES (?,?)", (task_id, field))
                    # A person's edit supersedes any AI value waiting for review.
                    pending = json.loads(row["ai_suggestions_json"] or "{}")
                    if field in pending:
                        pending.pop(field)
                        changed["ai_suggestions_json"] = json.dumps(pending, ensure_ascii=False)
            if "title" in changes:
                if row["title_source"] != "user":
                    changed["title_source"] = "user"
                if row["suggestion_title"] is not None:
                    changed["suggestion_title"] = None
                    changed["suggestion_reason"] = None
            if changed:
                # All field names come from the allowlist above or these fixed internal fields.
                assignments = ",".join(key + "=?" for key in changed)
                connection.execute(
                    "UPDATE tasks SET " + assignments + " WHERE id=?",
                    list(changed.values()) + [task_id],
                )
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_reset_title(self, task_id):
        """Return naming to the automatic policy; the manual name is discarded."""
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if row["title_source"] == "user":
                connection.execute("UPDATE tasks SET title_source='ai',suggestion_title=NULL,suggestion_reason=NULL WHERE id=?", (task_id,))
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_release_field(self, task_id, field, accept_suggestion=False):
        """Let AI maintain a field again; optionally adopt its pending value."""
        if field not in self.LOCKABLE:
            raise StoreError("field must be one of: " + ", ".join(self.LOCKABLE))
        _boolean(accept_suggestion, "accept_suggestion")
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            pending = json.loads(row["ai_suggestions_json"] or "{}")
            value = pending.pop(field, None)
            connection.execute("DELETE FROM trace_field_locks WHERE task_id=? AND field=?", (task_id, field))
            assignments, values = ["ai_suggestions_json=?"], [json.dumps(pending, ensure_ascii=False)]
            if accept_suggestion and isinstance(value, str):
                assignments.append(field + "=?")
                values.append(value)
            connection.execute("UPDATE tasks SET " + ",".join(assignments) + " WHERE id=?", values + [task_id])
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_dismiss_suggestion(self, task_id, field):
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            pending = json.loads(row["ai_suggestions_json"] or "{}")
            if pending.pop(field, None) is not None:
                connection.execute("UPDATE tasks SET ai_suggestions_json=? WHERE id=?",
                                   (json.dumps(pending, ensure_ascii=False), task_id))
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_edit_node(self, task_id, node_id, summary):
        """A person's wording for a trace point; AI and folding keep it."""
        _text(summary, "summary", required=True)
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            node = connection.execute("SELECT * FROM nodes WHERE task_id=? AND id=?", (task_id, node_id)).fetchone()
            if node is None:
                raise StoreError("Node not found in this task.")
            connection.execute("UPDATE nodes SET summary=?,summary_source='manual',summarized_at=COALESCE(summarized_at,?) WHERE id=?",
                               (summary.strip(), _now(), node_id))
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_edit_work(self, task_id, work_id, text):
        """A person's wording for a work item; AI may still change its state, not its text."""
        _text(text, "text", required=True)
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            item = connection.execute("SELECT * FROM trace_work_items WHERE task_id=? AND id=?", (task_id, work_id)).fetchone()
            if item is None:
                raise StoreError("Work item not found in this task.")
            connection.execute("INSERT OR IGNORE INTO trace_field_locks VALUES (?,?)", (task_id, "work:" + work_id))
            connection.execute("UPDATE trace_work_items SET text=?,updated_at=? WHERE id=?", (text.strip(), _now(), work_id))
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_edit_stage(self, task_id, title, new_title=None, delete=False, fixed=None):
        """A person's change to one entry of the task's path: reword it (which fixes it), fix or
        release it, or delete it. AI keeps a fixed entry as written."""
        _text(title, "title", required=True)
        _boolean(delete, "delete")
        if new_title is not None:
            _text(new_title, "new_title", required=True)
            new_title = " ".join(new_title.split())
            if len(new_title) > 80:
                raise StoreError("A stage name is at most 80 characters.")
        if fixed is not None:
            _boolean(fixed, "fixed")
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            stages = json.loads(row["stages_json"] or "[]")
            index = next((i for i, item in enumerate(stages) if item.get("title") == title), None)
            if index is None:
                raise StoreError("Stage not found in this task.")
            if delete:
                del stages[index]
            else:
                if new_title is not None and new_title != title:
                    if any(item.get("title", "").lower() == new_title.lower() for item in stages):
                        raise StoreError("Another stage already has this name.")
                    stages[index]["title"], fixed = new_title, True if fixed is None else fixed
                if fixed is True:
                    stages[index]["fixed"] = True
                elif fixed is False:
                    stages[index].pop("fixed", None)
            connection.execute("UPDATE tasks SET stages_json=? WHERE id=?", (json.dumps(stages, ensure_ascii=False), task_id))
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    FIXABLE = ("title", "summary", "status", "next_step")

    def task_set_fixed(self, task_id, target, fixed):
        """Toggle the person's "fixed" mark: AI keeps fixed text unchanged.

        target: title | summary | status | next_step | work:<id> | node:<id>.
        Editing by hand turns it on; turning it off lets AI rewrite the text
        on a later turn (the current text stays until then).
        """
        _boolean(fixed, "fixed")
        _text(target, "target", required=True)
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if target == "title":
                if fixed and row["title_source"] != "user":
                    # Fix whatever name is shown now (AI name if there is one).
                    shown = row["ai_title"] or row["title"]
                    connection.execute("UPDATE tasks SET title=?,title_source='user' WHERE id=?", (shown, task_id))
                elif not fixed and row["title_source"] == "user":
                    # Keep showing this name until AI proposes another.
                    connection.execute("UPDATE tasks SET title_source='ai',ai_title=?,suggestion_title=NULL,suggestion_reason=NULL WHERE id=?",
                                       (row["title"], task_id))
            elif target in self.LOCKABLE or target.startswith(("work:", "decision:")):
                if target.startswith("work:") and connection.execute(
                        "SELECT 1 FROM trace_work_items WHERE task_id=? AND id=?", (task_id, target[5:])).fetchone() is None:
                    raise StoreError("Work item not found in this task.")
                if target.startswith("decision:") and connection.execute(
                        "SELECT 1 FROM trace_decisions WHERE task_id=? AND id=?", (task_id, target[9:])).fetchone() is None:
                    raise StoreError("Decision not found in this task.")
                if fixed:
                    connection.execute("INSERT OR IGNORE INTO trace_field_locks VALUES (?,?)", (task_id, target))
                else:
                    connection.execute("DELETE FROM trace_field_locks WHERE task_id=? AND field=?", (task_id, target))
            elif target.startswith("node:"):
                node = connection.execute("SELECT * FROM nodes WHERE task_id=? AND id=?", (task_id, target[5:])).fetchone()
                if node is None:
                    raise StoreError("Node not found in this task.")
                source = "manual" if fixed else ("ai" if node["summarized_at"] else "capture")
                connection.execute("UPDATE nodes SET summary_source=? WHERE id=?", (source, node["id"]))
            else:
                raise StoreError("Unknown target: " + target)
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_set_work_state(self, task_id, work_id, state):
        """Manual correction of a work item; recorded with basis 'manual'."""
        if state not in self.WORK_STATES:
            raise StoreError("state must be one of: " + ", ".join(self.WORK_STATES))
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            item = connection.execute("SELECT * FROM trace_work_items WHERE task_id=? AND id=?", (task_id, work_id)).fetchone()
            if item is None:
                raise StoreError("Work item not found in this task.")
            if item["state"] != state:
                connection.execute("UPDATE trace_work_items SET state=?,basis='manual',updated_at=? WHERE id=?",
                                   (state, _now(), work_id))
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_record_progress(self, task_id, event_key, summary, kind, source, status=None):
        _text(event_key, "event_key", required=True)
        _text(summary, "summary", required=True)
        if kind not in self.NODE_KINDS:
            raise StoreError("kind must be one of: " + ", ".join(self.NODE_KINDS))
        if not isinstance(source, dict):
            raise StoreError("source must be an object containing excerpt.")
        if set(source) - {"chat_id", "turn_id", "url", "excerpt"}:
            raise StoreError("source only accepts chat_id, turn_id, url, and excerpt.")
        if "excerpt" not in source:
            raise StoreError("source.excerpt is required.")
        _text(source["excerpt"], "source.excerpt")
        for key in ("chat_id", "turn_id", "url"):
            if source.get(key) is not None:
                _text(source[key], "source." + key)
        if status is not None:
            _text(status, "status")
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            existing = connection.execute(
                "SELECT id FROM sources WHERE task_id=? AND event_key=?", (task_id, event_key)
            ).fetchone()
            if existing is not None:
                # Retries never overwrite later user edits, read states, or merged nodes.
                return {"task": self._full_task(connection, task_id)}
            node_id = "node_" + uuid.uuid4().hex
            source_id = "source_" + uuid.uuid5(
                uuid.NAMESPACE_URL, "task-trace:%s:%s" % (task_id, event_key)
            ).hex
            timestamp = _now()
            position = connection.execute(
                "SELECT COALESCE(MAX(position),0)+1 FROM nodes WHERE task_id=?", (task_id,)
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO nodes(id,task_id,summary,kind,position,created_at,summary_source) VALUES (?,?,?,?,?,?,'manual')",
                (node_id, task_id, summary, kind, position, timestamp),
            )
            connection.execute(
                """INSERT INTO sources
                   (id,task_id,node_id,event_key,chat_id,turn_id,url,excerpt,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (source_id, task_id, node_id, event_key, source.get("chat_id"),
                 source.get("turn_id"), source.get("url"), source["excerpt"], timestamp),
            )
            if status is not None:
                connection.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_merge_progress(self, task_id, node_ids, summary):
        _text(summary, "summary", required=True)
        if not isinstance(node_ids, list) or len(node_ids) < 2:
            raise StoreError("Select at least two consecutive temporary progress nodes to merge.")
        for node_id in node_ids:
            _text(node_id, "node_ids item", required=True)
        if len(set(node_ids)) != len(node_ids):
            raise StoreError("node_ids must not contain duplicates.")
        with self._transaction(write=True) as connection:
            return self._merge_progress(connection, task_id, node_ids, summary)

    def _merge_progress(self, connection, task_id, node_ids, summary):
        """Validated internal operation, reusable inside an existing transaction."""
        self._task_row(connection, task_id)
        all_nodes = connection.execute(
            "SELECT * FROM nodes WHERE task_id=? ORDER BY position", (task_id,)
        ).fetchall()
        selected_ids = set(node_ids)
        indexes = [i for i, row in enumerate(all_nodes) if row["id"] in selected_ids]
        if len(indexes) != len(node_ids):
            raise StoreError("One or more nodes do not belong to this task.")
        if indexes != list(range(indexes[0], indexes[-1] + 1)):
            raise StoreError("Only consecutive nodes can be merged; do not cross other nodes.")
        selected = [all_nodes[i] for i in indexes]
        if any(row["kind"] != "progress" or row["pinned"] for row in selected):
            raise StoreError("Decision, milestone, and pinned nodes cannot be merged.")
        placeholders = ",".join("?" for _ in node_ids)
        source_chats = connection.execute(
            "SELECT DISTINCT chat_id FROM sources WHERE node_id IN (" + placeholders + ")",
            node_ids,
        ).fetchall()
        if (len(source_chats) != 1 or source_chats[0]["chat_id"] is None
                or not source_chats[0]["chat_id"].strip()):
            # Non-Codex harnesses deliberately do not invent Codex chat IDs.
            # Their captured source_key is an equally strict session namespace.
            capture = connection.execute("SELECT 1 FROM sqlite_master WHERE name='capture_turns'").fetchone()
            identities = connection.execute("SELECT s.id,c.source_key FROM sources s LEFT JOIN capture_turns c ON c.source_id=s.id WHERE s.node_id IN (" + placeholders + ")", node_ids).fetchall() if capture else []
            if not identities or any(not item["source_key"] for item in identities) or len({item["source_key"] for item in identities}) != 1:
                raise StoreError("Every source must have the same known chat or captured session before its progress nodes can be merged.")
        new_id = "node_" + uuid.uuid4().hex
        # Move the first old node out of its position before inserting the replacement.
        free_position = connection.execute(
            "SELECT COALESCE(MAX(position),0)+1 FROM nodes WHERE task_id=?", (task_id,)
        ).fetchone()[0]
        connection.execute("UPDATE nodes SET position=? WHERE id=?", (free_position, selected[0]["id"]))
        connection.execute(
            "INSERT INTO nodes(id,task_id,summary,kind,position,created_at,summary_source) VALUES (?,?,?,'progress',?,?,'ai')",
            (new_id, task_id, summary, selected[0]["position"], selected[0]["created_at"]),
        )
        connection.execute(
            "UPDATE sources SET node_id=? WHERE node_id IN (" + placeholders + ")",
            [new_id] + node_ids,
        )
        connection.execute("DELETE FROM nodes WHERE id IN (" + placeholders + ")", node_ids)
        self._touch(connection, task_id)
        return {"task": self._full_task(connection, task_id)}

    def task_mark_read(self, task_id, source_ids):
        if not isinstance(source_ids, list):
            raise StoreError("source_ids must be an array of source IDs.")
        for source_id in source_ids:
            _text(source_id, "source_ids item", required=True)
        source_ids = list(dict.fromkeys(source_ids))
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            if source_ids:
                placeholders = ",".join("?" for _ in source_ids)
                matches = connection.execute(
                    "SELECT id,is_read FROM sources WHERE task_id=? AND id IN (" + placeholders + ")",
                    [task_id] + source_ids,
                ).fetchall()
                if len(matches) != len(source_ids):
                    raise StoreError("One or more sources do not belong to this task; nothing was marked read.")
                if any(not row["is_read"] for row in matches):
                    connection.execute(
                        "UPDATE sources SET is_read=1 WHERE task_id=? AND id IN (" + placeholders + ")",
                        [task_id] + source_ids,
                    )
                    self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_pin_node(self, task_id, node_id, pinned):
        _text(node_id, "node_id", required=True)
        _boolean(pinned, "pinned")
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            row = connection.execute(
                "SELECT pinned FROM nodes WHERE task_id=? AND id=?", (task_id, node_id)
            ).fetchone()
            if row is None:
                raise StoreError("Node not found in this task.")
            if bool(row["pinned"]) != pinned:
                connection.execute("UPDATE nodes SET pinned=? WHERE id=?", (int(pinned), node_id))
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_edit_decision(self, task_id, decision_id, statement):
        """A person's wording for a decision. AI never rewrites decisions, only supersedes or revokes them."""
        _text(statement, "statement", required=True)
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            if connection.execute("SELECT 1 FROM trace_decisions WHERE task_id=? AND id=? AND deleted_at IS NULL",
                                  (task_id, decision_id)).fetchone() is None:
                raise StoreError("Decision not found in this task.")
            connection.execute("UPDATE trace_decisions SET statement=? WHERE id=?", (statement.strip(), decision_id))
            connection.execute("INSERT OR IGNORE INTO trace_field_locks VALUES (?,?)", (task_id, "decision:" + decision_id))
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    DELETABLE = {"node": "nodes", "decision": "trace_decisions", "work": "trace_work_items"}

    def task_delete_item(self, task_id, kind, item_id):
        """Remove a trace point, decision or work item at the user's request.

        Soft delete: the row keeps its data with deleted_at set, so it can be
        recovered from the database; it no longer appears or reaches the AI.
        """
        table = self.DELETABLE.get(kind)
        if table is None:
            raise StoreError("kind must be node, decision or work.")
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            changed = connection.execute("UPDATE %s SET deleted_at=? WHERE task_id=? AND id=? AND deleted_at IS NULL" % table,
                                         (_now(), task_id, item_id)).rowcount
            if not changed:
                raise StoreError("Item not found in this task.")
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_delete(self, task_id):
        """Remove a card from Task Trace at the user's request (soft delete, recoverable from the database)."""
        with self._transaction(write=True) as connection:
            self._task_row(connection, task_id)
            connection.execute("UPDATE tasks SET deleted_at=?,pinned=0,revision=revision+1 WHERE id=?", (_now(), task_id))
            return {"task": self._full_task(connection, task_id)}

    def task_suggest_topic(self, task_id, title, reason):
        _text(title, "title", required=True)
        _text(reason, "reason", required=True)
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if title == row["title"]:
                raise StoreError("The suggested title already matches the current title.")
            if (row["suggestion_title"], row["suggestion_reason"]) != (title, reason):
                connection.execute(
                    "UPDATE tasks SET suggestion_title=?,suggestion_reason=? WHERE id=?",
                    (title, reason, task_id),
                )
                self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}

    def task_resolve_topic(self, task_id, accept):
        _boolean(accept, "accept")
        with self._transaction(write=True) as connection:
            row = self._task_row(connection, task_id)
            if row["suggestion_title"] is None:
                raise StoreError("This task has no pending topic suggestion.")
            if accept:
                connection.execute(
                    "UPDATE tasks SET title=?,title_source='user' WHERE id=?",
                    (row["suggestion_title"], task_id),
                )
            connection.execute(
                "UPDATE tasks SET suggestion_title=NULL,suggestion_reason=NULL WHERE id=?", (task_id,)
            )
            self._touch(connection, task_id)
            return {"task": self._full_task(connection, task_id)}


# A short alias is convenient for callers embedding the store.
Store = TaskTraceStore
