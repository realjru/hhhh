"""Evidence-scoped summary schema and deterministic admission rules (stdlib)."""
import hashlib
import json
from pathlib import Path
import re
import uuid


def _object(properties):
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(properties)}


def _array(items):
    return {"type": "array", "items": items}


STRING = {"type": "string"}
EVIDENCE = _array(_object({"id": STRING, "quote": STRING}))
SCHEMA = _object({
    "schema_version": {"type": "integer", "enum": [2]},
    "title": STRING, "title_reason": STRING, "summary": STRING, "status": STRING,
    "decisions": _array(_object({
        "id": STRING, "statement": STRING, "rationale": STRING,
        "alternatives": _array(_object({"option": STRING, "reason": STRING})),
        "evidence": EVIDENCE, "supersedes": _array(STRING)})),
    "work_items": _array(_object({
        "id": STRING, "text": STRING,
        "state": {"type": "string", "enum": ["todo", "doing", "blocked", "done"]},
        "evidence": EVIDENCE, "reopen_reason": STRING})),
    "nodes": _array(_object({
        "node_id": STRING, "summary": STRING,
        "kind": {"type": "string", "enum": ["progress", "milestone"]},
        "evidence": EVIDENCE})),
    "merges": _array(_object({"node_ids": _array(STRING), "summary": STRING})),
})
INSTRUCTION = (Path(__file__).parent / "prompts" / "trace-summary.md").read_text(encoding="utf-8")


def schema_check(value, schema=SCHEMA, path="result"):
    """Small strict checker for the closed schema; no optional third-party validator."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["properties"]):
            raise ValueError(path + ": 字段不符合归纳契约")
        for key, child in schema["properties"].items():
            schema_check(value[key], child, path + "." + key)
    elif kind == "array":
        if not isinstance(value, list) or len(value) > 200:
            raise ValueError(path + ": 必须是至多 200 项的数组")
        for index, child in enumerate(value):
            schema_check(child, schema["items"], path + "[%d]" % index)
    elif kind == "string":
        if not isinstance(value, str) or len(value) > 12000:
            raise ValueError(path + ": 文本格式或长度无效")
    elif kind == "integer" and type(value) is not int:
        raise ValueError(path + ": 必须是整数")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(path + ": 枚举值无效")


def own_event(payload):
    """Exclude only instrumentation commands, never arbitrary quoted user prose."""
    if payload.get("tool_name") in ("trace_prepare", "trace_submit"):
        return True
    tool = payload.get("tool_input") or {}
    if not isinstance(tool, dict):
        tool = {"command": tool}
    command = str(tool.get("command") or tool.get("cmd") or tool.get("code") or "")
    return bool(re.search(r"(?:^|[/\s])summary_bridge\.py['\"]?\s+(?:prepare|submit)(?:\s|$)", command)
                or re.search(r"(?:^|[/\s])trace_checkpoint\.py['\"]?(?:\s|$)", command))


def build_context(task, store=None, turn_id=None, settings=None):
    """Complete decision ledger plus bounded recent source/event evidence.

    Ordinary old progress is bounded; important nodes and decision evidence are
    always retained. Unit text is never clipped: a quote admitted here can be
    located in the original source. Overall size is bounded by selecting units.
    """
    settings = settings or {"ai": {"title_mode": "ai"}}
    nodes = task.get("nodes", [])
    chosen = [n for index, n in enumerate(nodes)
              if index >= len(nodes) - 32 or n.get("pinned") or n.get("kind") != "progress"]
    context = {key: task.get(key, "") for key in ("id", "title", "title_source", "summary", "status")}
    context.update(title_policy=settings.get("ai", {}).get("title_mode", "ai"),
                   session_title=task.get("session_title"), manual_fields=task.get("manual_fields", []),
                   decisions=json.loads(json.dumps(task.get("decisions", []))),
                   work_items=json.loads(json.dumps(task.get("work_items", []))),
                   nodes=[], evidence=[], omitted_progress_nodes=len(nodes) - len(chosen))
    for node in chosen:
        context["nodes"].append({"node_id": node["id"], "summary": node["summary"],
                                 "kind": node["kind"], "pinned": node.get("pinned", False),
                                 "summary_source": node.get("summary_source", "capture"),
                                 "source_ids": [s["id"] for s in node["sources"]]})
        for source in node["sources"]:
            context["evidence"].append({
                "id": "source:" + source["id"], "source_id": source["id"],
                "kind": "source", "role": "conversation", "node_id": node["id"],
                "text": source["excerpt"], "created_at": source.get("created_at"),
                "chat_id": source.get("chat_id"), "turn_id": source.get("turn_id")})
    if store is not None:
        with store._transaction() as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "capture_threads" in tables:
                runtime = db.execute("SELECT * FROM capture_threads WHERE task_id=?", (task["id"],)).fetchone()
                if runtime:
                    runtime = dict(runtime)
                    context["session_title"] = runtime.get("session_title") or context["session_title"]
                    context["session"] = {k: runtime.get(k) for k in ("harness", "session_id", "thread_id", "source_key")}
            if "capture_turns" in tables:
                for unit in context["evidence"]:
                    turn = db.execute("SELECT last_event_at,prompt_at FROM capture_turns WHERE source_id=?", (unit.get("source_id"),)).fetchone()
                    if turn:
                        unit["created_at"] = turn["last_event_at"] or turn["prompt_at"] or unit["created_at"]
            if "capture_events" in tables:
                rows = db.execute("SELECT * FROM capture_events WHERE task_id=? ORDER BY sequence DESC LIMIT 160",
                                  (task["id"],)).fetchall()
                for row in reversed(rows):
                    payload = json.loads(row["payload_json"])
                    if own_event(payload):
                        continue
                    # Current-turn tool evidence makes pre-final submission useful.
                    # Prompt/Stop are already represented by source units.
                    event = row["event_name"]
                    if event not in ("PostToolUse", "PostToolUseFailure", "AgentResponse"):
                        continue
                    text = "\n".join(key + ": " + (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
                                     for key, value in payload.items()
                                     if key in ("tool_name", "tool_input", "tool_response", "tool_output", "error", "error_message", "last_assistant_message", "text"))
                    if text:
                        context["evidence"].append({"id": "event:" + row["event_id"], "event_id": row["event_id"],
                            "kind": "event", "role": "tool" if event.startswith("Post") else "assistant",
                            "event_name": event, "text": text, "created_at": row["occurred_at"] or row["received_at"],
                            "turn_id": row["turn_id"], "node_id": row["node_id"]})
    # Past decisions retain their complete evidence even after progress compaction.
    seen = {e["id"]: e for e in context["evidence"]}
    for record in context["decisions"] + context["work_items"]:
        for unit in record.get("evidence", []):
            current = seen.get(unit["id"])
            # A corrected Stop may replace an assistant excerpt. Historical
            # decisions still cite the original immutable snapshot, explicitly
            # versioned so it is never confused with today's text at that ID.
            if current and unit.get("quote") and unit["quote"] not in current["text"] and "text" in unit:
                unit["id"] += "@" + hashlib.sha256(unit["text"].encode()).hexdigest()[:16]
            if unit["id"] not in seen and "text" in unit:
                context["evidence"].append(dict(unit))
                seen[unit["id"]] = unit
    context["evidence"].sort(key=lambda unit: unit.get("created_at") or "")
    for index, unit in enumerate(context["evidence"]):
        unit["order"] = index
    if len(json.dumps(context, ensure_ascii=False)) > 1200000:
        raise ValueError("归纳上下文过大；未静默截断重要证据，请先缩小任务。")
    return context


def context_fingerprint(context):
    return hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _stable_id(task_id, prefix, identifier, known):
    if identifier in known:
        return identifier
    if not identifier.startswith("new:") or not 4 < len(identifier) <= 100:
        raise ValueError("新增记录必须使用 new:<稳定语义标识>；既有记录必须引用已有 id")
    return prefix + uuid.uuid5(uuid.NAMESPACE_URL, task_id + ":" + identifier).hex


def validate_records(result, context):
    """Resolve scoped IDs and exact citations before any transaction mutates data."""
    schema_check(result)
    if not result["title"].strip() or len(result["title"]) > 48 or "\n" in result["title"]:
        raise ValueError("任务名必须为 48 字符以内的单行短名称")
    pool = {e["id"]: e for e in context["evidence"]}
    decisions = {d["id"]: d for d in context.get("decisions", [])}
    work = {w["id"]: w for w in context.get("work_items", [])}

    def snapshots(refs):
        if not refs:
            raise ValueError("决定和工作状态必须有证据")
        found = []
        for ref in refs:
            unit = pool.get(ref["id"])
            if unit is None or not ref["quote"].strip() or ref["quote"] not in unit["text"]:
                raise ValueError("证据不属于当前任务或 quote 不是原文中的连续片段")
            found.append(dict(unit, quote=ref["quote"]))
        return found

    def fresh_evidence(new, previous):
        def position(unit):
            return (unit.get("created_at") or "", unit.get("text", "").find(unit.get("quote", "")))
        latest = max((position(unit) for unit in previous), default=("", -1))
        known = {(unit["id"], unit["quote"]) for unit in previous}
        return any((unit["id"], unit["quote"]) not in known and position(unit) > latest for unit in new)

    output = {"decisions": [], "work_items": [], "nodes": []}
    known_nodes = {n["node_id"]: n for n in context["nodes"]}
    seen_nodes = set()
    for node in result["nodes"]:
        if node["node_id"] not in known_nodes or node["node_id"] in seen_nodes or not node["summary"].strip():
            raise ValueError("节点无效或重复")
        seen_nodes.add(node["node_id"])
        refs = snapshots(node["evidence"])
        if any(unit.get("node_id") != node["node_id"] for unit in refs):
            raise ValueError("节点证据必须来自同一真实回合，不可跨节点引用")
        output["nodes"].append(dict(node, evidence=refs))
    # A first checkpoint after downtime may contain an entire choice history.
    # Resolve all local aliases before linking, so cold catch-up is lossless.
    aliases = {r["id"]: _stable_id(context["id"], "decision_", r["id"], decisions) for r in result["decisions"]}
    batch = {aliases[r["id"]]: dict(r, evidence=snapshots(r["evidence"])) for r in result["decisions"]}
    available_decisions = dict(decisions, **batch)
    for key, prefix, known in (("decisions", "decision_", decisions), ("work_items", "work_", work)):
        seen = set()
        for record in result[key]:
            identifier = _stable_id(context["id"], prefix, record["id"], known)
            if identifier in seen:
                raise ValueError("同次提交不能重复记录 id")
            seen.add(identifier)
            record = dict(record, id=identifier, evidence=snapshots(record["evidence"]))
            if not (record.get("statement") or record.get("text") or "").strip():
                raise ValueError("决定或工作内容不能为空")
            if key == "decisions":
                if identifier in decisions and record["statement"].strip() != decisions[identifier]["statement"].strip():
                    raise ValueError("既有决定不能改写；改变选择请新建并引用 supersedes")
                if len(set(record["supersedes"])) != len(record["supersedes"]):
                    raise ValueError("supersedes 不得重复")
                record["supersedes"] = [aliases.get(previous, previous) for previous in record["supersedes"]]
                if identifier in decisions and record["supersedes"] != decisions[identifier].get("supersedes", []):
                    raise ValueError("既有决定的替代关系不能重写")
                for previous in record["supersedes"]:
                    if previous not in available_decisions or previous == identifier:
                        raise ValueError("supersedes 必须引用本任务既有或本次提交的决定")
                    if available_decisions[previous].get("superseded_by") not in (None, identifier):
                        raise ValueError("已被替代的决定不能再次直接替代；请引用当前选择")
                    if not fresh_evidence(record["evidence"], available_decisions[previous]["evidence"]):
                        raise ValueError("改变选择必须引用新的证据")
            elif identifier in work and work[identifier]["state"] == "done" and record["state"] != "done":
                if not record["reopen_reason"].strip() or not fresh_evidence(record["evidence"], work[identifier]["evidence"]):
                    raise ValueError("已完成工作需要明确返工理由和新证据才可重开")
            output[key].append(record)
    edges = {record["id"]: record["supersedes"] for record in output["decisions"]}
    replacing = {}
    def visit(identifier, path):
        if identifier in path:
            raise ValueError("决定替代关系不能成环")
        for previous in edges.get(identifier, []):
            if previous in replacing and replacing[previous] != identifier:
                raise ValueError("同一决定不能同时被两个不同选择替代")
            replacing[previous] = identifier
            visit(previous, path | {identifier})
    for identifier in edges:
        visit(identifier, set())
    return output


def apply_records(db, task_id, records, timestamp):
    """Called inside the same transaction as task/node edits and token admission."""
    ordered = []
    pending = {record["id"]: record for record in records["decisions"]}
    def append(identifier):
        record = pending.pop(identifier, None)
        if record is None:
            return
        for previous in record["supersedes"]:
            append(previous)
        ordered.append(record)
    for identifier in list(pending):
        append(identifier)
    position = db.execute("SELECT COALESCE(MAX(position),0) FROM trace_decisions WHERE task_id=?", (task_id,)).fetchone()[0]
    for record in ordered:
        existing = db.execute("SELECT * FROM trace_decisions WHERE id=?", (record["id"],)).fetchone()
        if existing:
            if existing["task_id"] != task_id:
                raise ValueError("决定身份冲突")
            # Decisions are historical facts. A new choice must use supersedes.
            continue
        position += 1
        occurred = max((e.get("created_at") or "" for e in record["evidence"]), default="") or timestamp
        db.execute("INSERT INTO trace_decisions(id,task_id,statement,rationale,alternatives_json,evidence_json,supersedes_json,superseded_by,created_at,updated_at,position) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            record["id"], task_id, record["statement"], record["rationale"],
            json.dumps(record["alternatives"], ensure_ascii=False), json.dumps(record["evidence"], ensure_ascii=False),
            json.dumps(record["supersedes"]), None, occurred, timestamp, position))
    # Link after all inserts, including references to later array entries.
    for record in records["decisions"]:
        for previous in record["supersedes"]:
            db.execute("UPDATE trace_decisions SET superseded_by=?,updated_at=? WHERE id=? AND task_id=?",
                       (record["id"], timestamp, previous, task_id))
    for record in records["work_items"]:
        db.execute("""INSERT INTO trace_work_items(id,task_id,text,state,evidence_json,reopen_reason,created_at,updated_at,position)
            VALUES (?,?,?,?,?,?,?,?,(SELECT COALESCE(MAX(position),0)+1 FROM trace_work_items WHERE task_id=?))
            ON CONFLICT(id) DO UPDATE SET text=excluded.text,state=excluded.state,
            evidence_json=excluded.evidence_json,reopen_reason=excluded.reopen_reason,updated_at=excluded.updated_at""", (
            record["id"], task_id, record["text"], record["state"],
            json.dumps(record["evidence"], ensure_ascii=False), record["reopen_reason"], timestamp, timestamp, task_id))
