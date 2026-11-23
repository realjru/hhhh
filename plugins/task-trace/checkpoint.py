"""Task card checkpoints (contract v3), written by the AI that is doing the work.

The session AI already holds the conversation, so it does not re-read evidence.
It receives a compact card (current fields, active decisions, work items and
the turns not yet summarized) and returns a small delta. This module renders
that card, validates the delta against the ledger and applies it in one
transaction. Rules that keep the card truthful are enforced here, not only
asked for in the prompt:

* a decision needs a basis (user adopted / implemented / verified) — a mere
  proposal is rejected;
* a changed choice supersedes the old one, which stays in history;
* finishing work needs a basis; reopening finished work needs a reason;
* manual names, manually edited fields and notes are never overwritten;
* unread or important trace points are never folded away.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata
import uuid
from datetime import datetime, timedelta

from store import StoreError, _now

DECISION_BASIS = ("user", "implemented", "verified")
WORK_BASIS = ("user", "implemented", "verified")
TRACE_KINDS = ("progress", "milestone", "pivot", "issue")
WEIGHTS = ("key", "normal", "minor")
TOPIC = ("same", "refined", "shifted")
FIELD_LIMITS = {"title": 48, "goal": 160, "status": 160, "next": 140}
# The card is for recall at a glance: one short line each (display width; a Chinese character counts 2,
# so about 32 Chinese characters or 64 Latin ones), and a few short stage names.
LINE_WIDTH = 64
STAGE_WIDTH = 24
MAX_STAGES = 12  # Periods of work; changes of direction between them are not counted.
TOP_KEYS = {"title", "goal", "status", "next", "next_owner", "topic", "topic_note", "decisions", "work", "trace", "phases",
            "review", "stages"}
# A full review of goal, status and every decision is required this often (turns), and at
# once when many decisions have piled up without one: rules alone do not get it done.
REVIEW_EVERY = int(os.environ.get("TASK_TRACE_REVIEW_EVERY", "8"))  # Lower only in test labs.
REVIEW_DECISIONS = 12
WHY_LIMIT = 40  # A decision's reason, when one was actually given: a few words.
# Product decisions are kept at topic level: past this many, the review must merge same-topic ones.
DECISION_TOPICS = 15
# A merged decision is the topic's conclusion in one line.
MERGED_LIMIT = 80
# Longer decisions get a note: a decision is one choice, not a list.
DECISION_NOTE = 60
PROMPT_DIR = Path(__file__).parent / "prompts"
# Trace points kept unfolded at the end of a task, so recent context stays visible.
KEEP_RECENT = 3
# Ordinary (non-minor) progress is folded only when the trace grows past this.
NORMAL_FOLD_AFTER = 10


def width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def clip(text, limit):
    text = re.sub(r"\s+", " ", text or "").strip()
    if width(text) <= limit:
        return text
    used, out = 0, []
    for ch in text:
        used += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used > limit - 1:
            break
        out.append(ch)
    return "".join(out).rstrip(" ，,、:：;；") + "…"


def alias(identifier):
    """Short, stable handle shown to the AI: n/d/w + 6 hex characters."""
    prefix = {"node": "n", "decision": "d", "work": "w", "phase": "p"}[identifier.split("_", 1)[0]]
    return prefix + hashlib.sha256(identifier.encode()).hexdigest()[:6]


def digest(delta):
    return hashlib.sha256(json.dumps(delta, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class CheckpointRejected(StoreError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("；".join(errors))


def _scope(store):
    try:
        from settings import read_settings
        return read_settings(store.data_dir)["ai"].get("scope", "pinned")
    except Exception:
        return "pinned"


# ---------------------------------------------------------------- the card

def _turns(connection, task_id):
    """Turn metadata per node, when the node came from a captured round."""
    try:
        rows = connection.execute("""SELECT c.node_id,c.turn_id,c.prompt,c.response,c.state,c.prompt_at,c.last_event_at
            FROM capture_turns c JOIN capture_threads t ON t.source_key=c.source_key WHERE t.task_id=?""",
                                  (task_id,)).fetchall()
    except Exception:
        return {}
    return {row["node_id"]: dict(row) for row in rows}


TIDY_AFTER = 6  # ungrouped steps before the card asks for phases


def safe(text):
    """Stored text (from conversations and earlier AI updates) can never open or close the card's tags."""
    return (text or "").replace("<", "‹").replace(">", "›")


def card(connection, store, task_id, current_node=None, title_mode="ai"):
    """Return (text, task). The text is what the session AI sees: the recall card, nothing else.

    Only what the user needs to pick the task up again: name, goal, status, next step and the
    task's major stages. Details stay in the conversation; the card is rewritten whole each time.
    """
    task = store._full_task(connection, task_id)
    locks = set(task["manual_fields"])

    def fixed(text, is_fixed):
        text = safe(text)
        return "<fixed>%s</fixed>" % text if is_fixed else text

    if task["title_source"] == "user":
        name, name_note = fixed(task["title"], True), "named by the user"
    elif task.get("ai_title"):
        name, name_note = safe(task["ai_title"]), "your earlier name"
    else:
        name, name_note = safe(task["title"]), "provisional: give a short name"
    lines = ["Name: %s (%s)" % (name, name_note)]
    fields = (("Goal", "summary"), ("Status", "status"), ("Next", "next_step"))
    def stage_text(item):
        text = fixed(item.get("title") or "", bool(item.get("fixed")))
        return "(pivot: %s)" % text if item.get("kind") == "pivot" else text

    stages = [stage_text(item) for item in task.get("stages") or []]
    filled = {field: task.get(field) or "" for _, field in fields}
    wordy = [field for field, text in filled.items() if field not in locks and (width(text) > LINE_WIDTH or _is_list(text))]
    # Cards written under the older, detailed rules are not shown: their wording anchors the rewrite.
    rewrite = bool(wordy) or (any(filled.values()) and not stages)
    if rewrite:
        lines.append("This card was written under older, too detailed rules, so it is not shown. In this update, write the"
                     " whole card fresh from the whole conversation, following the rules.")
    owner = {"user": "waits on the user", "ai": "waits on the AI", "none": "finished, nothing pending"}.get(task.get("next_owner") or "", "")
    for label, field in fields:
        value = clip(filled[field], 400)  # In full: the AI rewrites it, so it must see all of it.
        if rewrite and field not in locks:
            value = ""
        suffix = " (%s)" % owner if field == "next_step" and value and owner else ""
        lines.append("%s: %s%s" % (label, fixed(value, field in locks) if value else "—", suffix))
    lines.append("Stages: %s" % (" → ".join(stages[:-1] + ["[%s]" % stages[-1]]) if stages and not rewrite else "—"))
    try:
        last = connection.execute("SELECT outcome,errors_json FROM trace_checkpoints WHERE task_id=? ORDER BY created_at DESC LIMIT 1",
                                  (task_id,)).fetchone()
    except Exception:
        last = None
    if last is not None and last["outcome"] == "rejected":
        # Sandboxed hosts may not show the command's result; report it here.
        lines.append("Your last update was rejected: " + clip("; ".join(json.loads(last["errors_json"] or "[]")), 300))
    return "\n".join(lines), task


def merge_stages(old, new, timestamp):
    """The new path with each entry's start time: a kept name keeps its own; a new name that replaces
    earlier entries (a merge or a rewording) starts where the first of them did; otherwise it starts now."""
    index = {(item.get("title") or "").lower(): i for i, item in enumerate(old)}
    matches = [index.get(item["title"].lower()) for item in new]
    result, pointer = [], 0
    for position, item in enumerate(new):
        entry = {"title": item["title"], "started_at": timestamp}
        if item["kind"] == "pivot":
            entry["kind"] = "pivot"
        match = matches[position]
        if match is not None:
            entry["started_at"] = old[match].get("started_at") or timestamp
            if old[match].get("fixed"):
                entry["title"], entry["fixed"] = old[match]["title"], True
            pointer = max(pointer, match + 1)
        else:
            later = next((m for m in matches[position + 1:] if m is not None and m >= pointer), None)
            replaced = old[pointer:later] if later is not None else old[pointer:]
            if replaced:
                entry["started_at"] = replaced[0].get("started_at") or timestamp
                pointer = later if later is not None else len(old)
            elif later is not None:
                entry["started_at"] = old[later].get("started_at") or timestamp
        result.append(entry)
    return result


def brief():
    return (PROMPT_DIR / "checkpoint-brief.md").read_text(encoding="utf-8").strip()


# ----------------------------------------------------------- validation

def _is_list(text):
    """Several items rather than one line: Chinese semicolons, line breaks, or two or more ';'."""
    return bool(re.search(r"[；\n]", text)) or text.count(";") >= 2


def _string(value, name, errors, limit=None, required=False):
    if value is None:
        if required:
            errors.append("%s must not be empty" % name)
        return None
    if not isinstance(value, str):
        errors.append("%s must be a string" % name)
        return None
    value = re.sub(r"[ \t]+", " ", value).strip()
    if required and not value:
        errors.append("%s must not be empty" % name)
        return None
    if limit and len(value) > limit:
        errors.append("%s is too long (at most %d characters)" % (name, limit))
        return None
    return value


def _resolve(identifier, table, errors, name):
    if not isinstance(identifier, str) or not identifier.strip():
        errors.append("%s is missing id" % name)
        return None
    key = identifier.strip()
    if key in table:
        return table[key]
    errors.append("%s refers to an unknown %s" % (name, key))
    return None


_WHO_ONLY = re.compile(r"^\s*(用户|the user|user)\s*(要求|提出|决定|指定|同意|说|requested|asked|asked for|wants|decided|request)?\s*[。.]?\s*$", re.I)


def _not_who(why):
    """A reason, not who decided ("用户要求" says nothing the basis does not)."""
    return "" if _WHO_ONLY.match(why or "") else why


def _items(text):
    """How many separate things a short phrase lists."""
    parts = [p for p in re.split(r"[；;]", text or "") if p.strip()]
    return max(len(parts), 1) + (sum(p.count("、") for p in parts) >= 2)


_STOP = {"the", "and", "for", "with", "from", "into", "this", "that", "use", "using", "only", "first", "later",
         "build", "make", "add", "all", "any", "not", "but", "are", "was", "will", "can", "via", "per"}


def _terms(text):
    text = (text or "").lower()
    words = {w for w in re.findall(r"[a-z][a-z0-9_.+-]{2,}", text) if w not in _STOP}
    runs = {r for r in re.findall(r"[\u4e00-\u9fff]{3,}", text)}
    return words | runs


def _stale_terms(task):
    """Words found only in decisions that no longer hold (superseded or revoked)."""
    gone = set().union(*[_terms(d["statement"]) for d in task["decisions"] if d["status"] != "accepted"] or [set()])
    alive = set().union(*[_terms(d["statement"]) for d in task["decisions"] if d["status"] == "accepted"] or [set()])
    return sorted(gone - alive)


def lint(plan, task):
    """Advice on an applied update, from the text the AI wrote (not the person's words)."""
    notes = []
    for entry in plan["trace"] + plan.get("extra_steps", []):
        if _items(entry["summary"]) >= 3:
            notes.append('step "%s" lists several things: give each its own step (repeat "turn":"current")' % clip(entry["summary"], 40))
    for record in plan["decisions"]:
        if len(record["statement"]) > DECISION_NOTE:
            notes.append('decision "%s" is long (%d characters): a decision is one choice in one line; '
                         'reword it shorter with its d id' % (clip(record["statement"], 30), len(record["statement"])))
    goal = task.get("summary") or ""
    if re.search(r"先做|先把|后续再|之后再|(?i:\bfirst\b.*\bthen\b)|(?i:\blater\b)", goal):
        notes.append("goal contains an order or phase (%s): the goal is the outcome; approach and phases are decisions" % clip(goal, 40))
    stale = _stale_terms(task)
    for label, field in (("goal", "summary"),):
        found = [term for term in stale if term in (task.get(field) or "").lower()]
        if found:
            notes.append("%s still mentions %s, which a superseded or revoked decision replaced: bring it up to date"
                         % (label, ", ".join('"%s"' % t for t in found[:3])))
    for phase in plan.get("phases", []):
        if len(phase.get("steps", [])) < 3:
            notes.append('phase "%s" has %d step(s): squash them into a nearby step instead' % (clip(phase.get("title") or "", 30), len(phase.get("steps", []))))
    steps = [n for n in task["nodes"] if n["summarized_at"] or n["summary_source"] == "manual"]
    keys = sum(1 for n in steps if n.get("importance") == "key")
    # Only about the steps an update wrote; recall-card updates write none.
    if (plan["trace"] or plan.get("extra_steps")) and len(steps) >= 8 and keys * 4 > len(steps):
        notes.append("%d of %d steps are key: keep key for a few turning points" % (keys, len(steps)))
    return notes[:4]


def _product_count(task):
    return sum(1 for d in task["decisions"] if d["status"] == "accepted" and d.get("category", "product") == "product")


def review_due(task):
    """(due, turns since the last review). Too many product decisions keeps a review due until merged."""
    since = task.get("last_review_at")
    turns = sum(1 for n in task["nodes"] if not since or n["created_at"] > since)
    active = sum(1 for d in task["decisions"] if d["status"] == "accepted")
    due = (turns >= REVIEW_EVERY or (since is None and active > REVIEW_DECISIONS and turns >= 1)
           or _product_count(task) > DECISION_TOPICS)
    return due, turns


def _validate_review(delta, task, plan, errors):
    review = delta.get("review")
    if review is None and "stages" in delta:
        # A recall-card update sends the whole card: that is the review. Decisions are no longer on the card.
        plan["review"] = {"practice": [], "product": []}
        return
    due, turns = review_due(task)
    if review is None:
        if due:
            errors.append('a review is due (%d turns since the last one): add "review": {"goal": "ok" or new text, '
                          '"status": the whole task now (rewritten), "decisions": {every d… on the card: "keep" | "practice" | '
                          '"superseded" (by a new decision in this update) | "revoke: <reason>"}}' % turns)
        return
    if not isinstance(review, dict) or set(review) - {"goal", "status", "decisions"}:
        errors.append('review must be {"goal", "status", "decisions"}')
        return
    result = {"practice": [], "product": []}
    if isinstance(review.get("status"), str) and review["status"].strip().lower() == "ok":
        errors.append('review.status must be rewritten: one sentence on where the whole task stands now '
                      '(what works, what is verified, what is open), not "ok"')
    for key, field in (("goal", "summary"), ("status", "status")):
        value = review.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append("review.%s must be \"ok\" or the new text" % key)
        elif value.strip().lower() != "ok" and field not in plan["fields"]:
            plan["fields"][field] = _string(value, "review." + key, errors, FIELD_LIMITS[key]) or task[field]
    active = {alias(d["id"]): d for d in task["decisions"] if d["status"] == "accepted"}
    answers = review.get("decisions")
    if not isinstance(answers, dict):
        errors.append("review.decisions must map every decision id on the card to a verdict")
        return
    missing = [ref for ref in active if ref not in answers]
    if missing:
        errors.append("review.decisions is missing: " + ", ".join(missing[:40]))
    superseded = {ref for record in plan["decisions"] for ref in record["supersedes"]}
    revoked = {item["id"] for item in plan["revoke"]}
    for ref, verdict in answers.items():
        target = active.get(ref)
        if target is None:
            errors.append("review.decisions: %s is not a decision in force on the card" % ref)
            continue
        verdict = verdict.strip() if isinstance(verdict, str) else ""
        locked = ("decision:" + target["id"]) in task["manual_fields"]
        if verdict == "keep":
            continue
        if locked:
            errors.append("review.decisions: %s is fixed by the user; it can only be kept" % ref)
        elif verdict in ("practice", "product"):
            if verdict != target.get("category", "product"):
                result[verdict].append(target["id"])
        elif verdict == "superseded":
            if target["id"] not in superseded:
                errors.append("review.decisions: %s is marked superseded, but no new decision in this update supersedes it" % ref)
        elif verdict.lower().startswith("revoke"):
            reason = verdict.split(":", 1)[1].strip() if ":" in verdict else ""
            if not reason:
                errors.append("review.decisions: %s needs \"revoke: <reason>\"" % ref)
            elif target["id"] not in revoked:
                plan["revoke"].append({"id": target["id"], "reason": clip(reason, 120), "node": None})
        else:
            errors.append("review.decisions: %s must be keep, practice, superseded or \"revoke: <reason>\"" % ref)
    # Merging is part of the review while there are too many product decisions.
    before = _product_count(task)
    if before > DECISION_TOPICS:
        retired = {ref for record in plan["decisions"] for ref in record["supersedes"]} | {item["id"] for item in plan["revoke"]}
        retired |= set(result["practice"])
        retired = {i for i in retired if any(d["id"] == i and d["status"] == "accepted" and d.get("category", "product") == "product"
                                             for d in task["decisions"])}
        added = sum(1 for record in plan["decisions"] if record.get("category", "product") == "product")
        after = before - len(retired) + added
        if after > DECISION_TOPICS:
            errors.append("review: %d product decisions are in force (limit %d). Merge decisions on the same topic into one "
                          "new decision that supersedes all of them (e.g. several naming and wording choices -> one "
                          "\"Unified app wording: …\"), until at most %d remain; this update leaves %d"
                          % (before, DECISION_TOPICS, DECISION_TOPICS, after))
    plan["review"] = result


def validate(delta, task, current_node=None):
    """Return a normalized plan or raise CheckpointRejected with every problem."""
    errors = []
    if not isinstance(delta, dict):
        raise CheckpointRejected(["the update must be a JSON object"])
    unknown = set(delta) - TOP_KEYS
    if unknown:
        errors.append("unknown fields: " + ", ".join(sorted(unknown)))
    plan = {"fields": {}, "decisions": [], "revoke": [], "reword": [], "work": [], "trace": [], "topic": "same", "topic_note": None}
    title = _string(delta.get("title"), "title", errors, FIELD_LIMITS["title"])
    if title is not None:
        if "\n" in title or not title:
            errors.append("title must be a short single-line name")
        elif re.match(r"^(用户|正在|讨论|帮我|请|关于)", title) or re.match(r"(?i)^(the user|user wants|discussing|help me|please|i want|we are|about)\b", title):
            errors.append("title must be a noun phrase (e.g. \"Offline export\"), not a sentence like \"The user wants…\" or \"Help me…\"")
        else:
            plan["fields"]["title"] = title
    examples = {"goal": ("制作一个交互方式类似微信的多 agent 协作平台", "A WeChat-like app where several AI agents work together"),
                "status": ("桌面端和 TUI 应用主体已完成，正在优化和测试", "The desktop and terminal apps are mostly done; polishing and testing"),
                "next": ("对测试效果不佳的现状进行策略调整", "Rethink the approach where testing went badly")}
    for key, field in (("goal", "summary"), ("status", "status"), ("next", "next_step")):
        if key in delta:
            value = _string(delta[key], key, errors, FIELD_LIMITS[key])
            if value is None:
                continue
            if width(value) > LINE_WIDTH or _is_list(value):
                example = examples[key][0 if re.search(r"[\u3400-\u9fff]", value) else 1]
                errors.append(("%s must be one short line about the whole task (at most %d Chinese / %d Latin characters, "
                               "no list): leave out features, file names, numbers and this turn's details, e.g. \"%s\"")
                              % (key, LINE_WIDTH // 2, LINE_WIDTH, example))
                continue
            plan["fields"][field] = value
    if "stages" in delta:
        shape = ("stages must be a list, oldest first: 1-%d names of periods of work, the last being the current one, "
                 "with {\"pivot\": \"…\"} between two of them for a change of direction" % MAX_STAGES)
        raw, items = delta["stages"], []
        valid = isinstance(raw, list) and bool(raw)
        for entry in raw if valid else []:
            kind = "stage"
            if isinstance(entry, dict) and set(entry) == {"pivot"}:
                entry, kind = entry["pivot"], "pivot"
            if not isinstance(entry, str):
                valid = False
                break
            title = re.sub(r"\s+", " ", re.sub(r"</?fixed>", "", entry)).strip()
            if kind == "pivot":
                title = re.sub(r"^(转向|pivot)\s*[：:]\s*", "", title, flags=re.I)
            if not title:
                valid = False
                break
            items.append({"title": title, "kind": kind})
        if not valid or items[-1]["kind"] != "stage":
            errors.append(shape)
        else:
            kept = [item for item in task.get("stages") or [] if item.get("fixed")]
            fixed_titles = {item["title"].lower() for item in kept}
            names = [item["title"].lower() for item in items]
            position, missing = 0, []
            for item in kept:  # The person's own wording stays, in the same order.
                try:
                    position = names.index(item["title"].lower(), position) + 1
                except ValueError:
                    missing.append(item["title"])
            count = sum(1 for item in items if item["kind"] == "stage")
            if missing:
                errors.append("stages: these were written by the user and must be sent unchanged, in the same order: "
                              + "; ".join(missing))
            elif count > MAX_STAGES:
                errors.append("stages has %d periods of work (at most %d): merge earlier ones into broader ones" % (count, MAX_STAGES))
            elif any((width(item["title"]) > STAGE_WIDTH or re.search(r"[；;、,，]", item["title"]))
                     and item["title"].lower() not in fixed_titles for item in items):
                errors.append("each stage is a short name for a whole period of work (at most %d Chinese / %d Latin characters, "
                              "one activity), e.g. \"优化交互设计及 UI\", \"测试\"" % (STAGE_WIDTH // 2, STAGE_WIDTH))
            elif len(set(names)) != len(names):
                errors.append("stages repeats a name")
            else:
                plan["stages"] = items
    if "next_owner" in delta:
        if delta["next_owner"] not in ("user", "ai", "none"):
            errors.append("next_owner must be user (the next step waits on the user), ai, or none (the task is finished)")
        else:
            plan["next_owner"] = delta["next_owner"]
    topic = delta.get("topic", "same")
    if topic not in TOPIC:
        errors.append("topic must be same/refined/shifted")
    else:
        plan["topic"] = topic
    plan["topic_note"] = _string(delta.get("topic_note"), "topic_note", errors, 120)
    if topic == "shifted" and not plan["topic_note"]:
        errors.append("topic=shifted needs topic_note saying what it shifted to")

    nodes = {alias(n["id"]): n for n in task["nodes"]}
    nodes.update({n["id"]: n for n in task["nodes"]})
    if current_node:
        nodes["current"] = next((n for n in task["nodes"] if n["id"] == current_node), None)
        if nodes["current"] is None:
            del nodes["current"]
    decisions = {}
    for item in task["decisions"]:
        decisions[alias(item["id"])] = item
        decisions[item["id"]] = item
    work = {}
    for item in task["work_items"]:
        work[alias(item["id"])] = item
        work[item["id"]] = item

    batch = {}
    for index, raw in enumerate(_list(delta.get("decisions"), "decisions", errors)):
        name = "decisions[%d]" % index
        if not isinstance(raw, dict):
            errors.append(name + " must be an object")
            continue
        extra = set(raw) - {"id", "text", "why", "basis", "supersedes", "merges", "refines", "turn", "revoke", "rejected", "kind"}
        if extra:
            errors.append(name + " has unknown fields: " + ", ".join(sorted(extra)))
        identifier = raw.get("id")
        if isinstance(identifier, str) and identifier in decisions:
            target = decisions[identifier]
            if "revoke" in raw:
                reason = _string(raw.get("revoke"), name + ".revoke", errors, 120, required=True)
                if target["status"] != "accepted":
                    errors.append(name + " can only revoke a decision still in force")
                elif ("decision:" + target["id"]) in task["manual_fields"]:
                    errors.append(name + " %s is fixed by the user and cannot be revoked" % identifier)
                elif reason:
                    plan["revoke"].append({"id": target["id"], "reason": reason, "node": _node(raw.get("turn"), nodes, errors, name)})
            elif "text" in raw or "why" in raw or "kind" in raw:
                # Same choice, better wording, a corrected detail, or moved between product
                # and practice. A different choice is a new decision that supersedes this one.
                text = _string(raw.get("text"), name + ".text", errors, 120) if "text" in raw else None
                why = _not_who(_string(raw.get("why"), name + ".why", errors, WHY_LIMIT) or "") if "why" in raw else None
                category = raw.get("kind", target.get("category", "product"))
                if category not in ("product", "practice"):
                    errors.append(name + " kind must be product or practice")
                elif ("decision:" + target["id"]) in task["manual_fields"]:
                    pass  # Fixed by the user: kept as written.
                elif ((text and text.strip() != target["statement"].strip()) or (why is not None and why != target["rationale"])
                      or category != target.get("category", "product")):
                    plan["reword"].append({"id": target["id"], "text": text or target["statement"],
                                           "why": target["rationale"] if why is None else why, "category": category})
            continue
        if not (isinstance(identifier, str) and identifier.startswith("new:") and 4 < len(identifier) <= 80):
            errors.append(name + " id must be new:<short-english-id> for a new decision, or a d id from the card")
            continue
        text = _string(raw.get("text"), name + ".text", errors, 160, required=True)
        # Optional and strict: only a reason actually given, short; "who decided" is not a reason.
        why = _not_who(_string(raw.get("why", ""), name + ".why", errors, WHY_LIMIT) or "")
        basis = raw.get("basis")
        if basis not in DECISION_BASIS:
            errors.append(name + " basis must be user (explicitly adopted) / implemented / verified; options only discussed or suggested are not decisions")
        # supersedes: the choice changed. merges: same-topic decisions folded into one, nothing changed.
        supersedes, merges, refines = [], [], []
        for key, bucket in (("supersedes", supersedes), ("merges", merges), ("refines", refines)):
            for ref in _list(raw.get(key), name + "." + key, errors):
                if isinstance(ref, str) and ref in batch:
                    bucket.append(batch[ref]["id"])
                    continue
                target = _resolve(ref, decisions, errors, name + "." + key)
                if target is None:
                    continue
                if key != "refines" and target["status"] != "accepted":
                    errors.append(name + " can only %s a decision still in force (%s was superseded or revoked)"
                                  % (key[:-1], ref))
                    continue
                if key != "refines" and ("decision:" + target["id"]) in task["manual_fields"]:
                    errors.append(name + " cannot %s %s: it is fixed by the user (refines is allowed)" % (key[:-1], ref))
                    continue
                bucket.append(target["id"])
        # One decision replacing several is a merge too (the earlier way to write it).
        merged = merges + (supersedes if len(supersedes) >= 2 else [])
        if merged and text and len(text) > MERGED_LIMIT:
            errors.append(name + " merges decisions but has %d characters (limit %d): state the topic and its current choice "
                          "in one line, e.g. \"Wording: partner, sect, resource\"; the merged originals keep the details"
                          % (len(text), MERGED_LIMIT))
        rejected = []
        for alt in _list(raw.get("rejected"), name + ".rejected", errors):
            if isinstance(alt, dict) and isinstance(alt.get("option"), str):
                rejected.append({"option": clip(alt["option"], 80), "reason": clip(str(alt.get("reason", "")), 120)})
            elif isinstance(alt, str):
                rejected.append({"option": clip(alt, 80), "reason": ""})
        if text and basis in DECISION_BASIS:
            category = raw.get("kind", "product")
            if category not in ("product", "practice"):
                errors.append(name + " kind must be product (what is built) or practice (how to work: testing, tools, process)")
                continue
            record = {"id": "decision_" + uuid.uuid5(uuid.NAMESPACE_URL, task["id"] + ":" + identifier).hex,
                      "category": category,
                      "statement": text, "rationale": why, "basis": basis, "supersedes": supersedes + merges,
                      "merged": merged, "refines": refines, "alternatives": rejected,
                      "node": _node(raw.get("turn", "current" if current_node else None), nodes, errors, name)}
            existing = next((d for d in task["decisions"] if d["id"] == record["id"]), None)
            if existing is not None:
                if existing["statement"].strip() != text.strip():
                    errors.append(name + " id %s is already used by another decision; use a different new: id and reference the old one with supersedes" % identifier)
                continue  # Same alias resubmitted: already recorded.
            batch[identifier] = record
            plan["decisions"].append(record)
    claimed = {}
    for record in plan["decisions"]:
        for previous in record["supersedes"]:
            if previous in claimed:
                errors.append("one old decision cannot be superseded by two new decisions")
            claimed[previous] = record["id"]

    for index, raw in enumerate(_list(delta.get("work"), "work", errors)):
        name = "work[%d]" % index
        if not isinstance(raw, dict):
            errors.append(name + " must be an object")
            continue
        extra = set(raw) - {"id", "text", "state", "basis", "note", "reopen", "turn"}
        if extra:
            errors.append(name + " has unknown fields: " + ", ".join(sorted(extra)))
        identifier = raw.get("id")
        state = raw.get("state")
        basis = raw.get("basis") or ""
        note = _string(raw.get("note", ""), name + ".note", errors, 120) or ""
        reopen = _string(raw.get("reopen", ""), name + ".reopen", errors, 120) or ""
        text = _string(raw.get("text"), name + ".text", errors, 80)
        if state is not None and state not in ("todo", "doing", "blocked", "done", "dropped", "paused"):
            errors.append(name + " state must be todo/doing/blocked/done/dropped/paused")
            continue
        if isinstance(identifier, str) and identifier.startswith("new:"):
            resolved = "work_" + uuid.uuid5(uuid.NAMESPACE_URL, task["id"] + ":" + identifier).hex
            if resolved in work:
                identifier = resolved  # Same alias as an earlier update: it is that item.
        if isinstance(identifier, str) and identifier in work:
            existing = work[identifier]
            if existing.get("basis") == "manual" and not reopen:
                # The person set this item by hand; AI does not override it.
                continue
            state = state or existing["state"]
            if existing["state"] == "done" and state in ("blocked", "paused", "dropped"):
                errors.append(name + " a done item cannot become %s; add new requirements or open questions as a new item and keep the original done (use reopen to todo/doing only for a defect in what was delivered)" % state)
                continue
            if existing["state"] == "done" and state != "done" and not reopen:
                errors.append(name + " moving a done item back to %s needs reopen describing the defect in what was delivered; add new requirements as a new item and keep the original done" % state)
                continue
            text_locked = ("work:" + existing["id"]) in task.get("manual_fields", [])
            entry = {"id": existing["id"], "new": False, "text": existing["text"] if text_locked else (text or existing["text"]), "state": state,
                     "basis": basis or existing.get("basis", ""), "note": note, "reopen": reopen,
                     "previous": existing["state"]}
        elif isinstance(identifier, str) and identifier.startswith("new:") and 4 < len(identifier) <= 80:
            if not text or not state:
                errors.append(name + " a new work item needs text and state")
                continue
            entry = {"id": "work_" + uuid.uuid5(uuid.NAMESPACE_URL, task["id"] + ":" + identifier).hex, "new": True,
                     "text": text, "state": state, "basis": basis, "note": note, "reopen": "", "previous": None}
        else:
            errors.append(name + " id must be a w id from the card, or new:<short-english-id>")
            continue
        if entry["state"] == "done" and entry["previous"] != "done" and entry["basis"] not in WORK_BASIS:
            errors.append(name + " done needs basis: implemented / verified / user (the user did it); planned or suggested work is not done")
            continue
        if entry["state"] == "blocked" and not entry["note"]:
            errors.append(name + " blocked needs a note saying on what")
            continue
        if entry["state"] == "dropped" and not entry["note"]:
            errors.append(name + " dropped needs a note saying why")
            continue
        if entry["state"] == "paused" and not entry["note"]:
            errors.append(name + " paused needs a note saying why and when to resume")
            continue
        # Notes explain obstacles and changes of course; a finished or ongoing
        # item needs none (except right after it was unblocked or reopened).
        if entry["state"] in ("done", "doing", "todo") and entry["previous"] not in ("blocked", "paused") and not entry["reopen"]:
            entry["note"] = ""
        entry["note"] = clip(entry["note"], 50)
        entry["node"] = _node(raw.get("turn", "current" if current_node else None), nodes, errors, name)
        plan["work"].append(entry)

    plan["squash"], plan["phases"], plan["extra_steps"] = [], [], []
    seen_nodes, absorbed = set(), set()
    described_turns = set()

    def movable(node, name):
        """A point that may be absorbed into, or squashed with, another step."""
        if node["summary_source"] == "manual" or node["pinned"]:
            errors.append(name + " cannot merge steps fixed by the user")
            return False
        if node["kind"] == "decision":
            errors.append(name + " cannot merge decisions")
            return False
        return True

    for index, raw in enumerate(_list(delta.get("trace"), "trace", errors)):
        name = "trace[%d]" % index
        if not isinstance(raw, dict):
            errors.append(name + " must be an object")
            continue
        if "squash" in raw:
            # Hindsight merge of adjacent ordinary steps (git rebase -i squash).
            extra = set(raw) - {"squash", "text", "kind", "weight"}
            if extra:
                errors.append(name + " has unknown fields: " + ", ".join(sorted(extra)))
            refs = _list(raw.get("squash"), name + ".squash", errors)
            members = [nodes.get(ref) if isinstance(ref, str) else None for ref in refs]
            if len(members) < 2 or any(member is None for member in members):
                errors.append(name + " squash needs at least two step ids from the card")
                continue
            if any(m["kind"] in ("milestone", "pivot") or m["importance"] == "key" for m in members):
                errors.append(name + " cannot merge milestones, pivots or key steps")
                continue
            if not all(movable(m, name) for m in members):
                continue
            ids = [m["id"] for m in members]
            if set(ids) & (seen_nodes | absorbed):
                errors.append(name + " refers to a step another trace entry in this update already uses")
                continue
            text = _string(raw.get("text"), name + ".text", errors, 100, required=True)
            kind, weight = raw.get("kind", "progress"), raw.get("weight", "normal")
            if kind not in ("progress", "issue") or weight not in ("normal", "minor"):
                errors.append(name + " a merged step's kind must be progress/issue and weight normal/minor")
                continue
            if text:
                absorbed.update(ids[1:])
                seen_nodes.add(ids[0])
                plan["squash"].append({"node_ids": ids, "summary": text, "kind": kind, "importance": weight})
            continue
        extra = set(raw) - {"turn", "turns", "text", "kind", "weight"}
        if extra:
            errors.append(name + " has unknown fields: " + ", ".join(sorted(extra)))
        node = nodes.get(raw.get("turn")) if isinstance(raw.get("turn"), str) else None
        if node is None:
            errors.append(name + " turn must be a step or turn id from the card, or current")
            continue
        unsummarized = not node["summarized_at"] and node["summary_source"] == "capture"
        if node["id"] in described_turns and unsummarized and not raw.get("turns"):
            # One turn that achieved several things: each further entry is its own step after it.
            text = _string(raw.get("text"), name + ".text", errors, 100, required=True)
            kind, weight = raw.get("kind", "progress"), raw.get("weight", "normal")
            if kind not in TRACE_KINDS or weight not in WEIGHTS:
                errors.append(name + " kind must be progress/milestone/pivot/issue and weight key/normal/minor")
            elif text:
                plan["extra_steps"].append({"after": node["id"], "summary": text, "kind": kind,
                                            "importance": "key" if kind == "milestone" else
                                            ("normal" if weight == "key" and kind != "pivot" else weight)})
            continue
        if node["id"] in seen_nodes or node["id"] in absorbed:
            errors.append(name + " describes the same step or turn twice")
            continue
        seen_nodes.add(node["id"])
        if unsummarized:
            described_turns.add(node["id"])
        take = []
        for ref in _list(raw.get("turns"), name + ".turns", errors):
            other = nodes.get(ref) if isinstance(ref, str) else None
            if other is None:
                errors.append(name + ".turns refers to an unknown turn %s" % ref)
                continue
            if other["id"] == node["id"]:
                continue
            if other["id"] in seen_nodes or other["id"] in absorbed:
                errors.append(name + ".turns: %s is already used elsewhere" % ref)
                continue
            if movable(other, name + ".turns"):
                absorbed.add(other["id"])
                take.append(other["id"])
        text = _string(raw.get("text"), name + ".text", errors, 100, required=True)
        kind = raw.get("kind", "progress")
        weight = raw.get("weight", "normal")
        if kind not in TRACE_KINDS:
            errors.append(name + " kind must be progress/milestone/pivot/issue (decisions go in decisions)")
            continue
        if weight not in WEIGHTS:
            errors.append(name + " weight must be key/normal/minor")
            continue
        if text:
            if kind in ("milestone", "pivot") and weight == "minor":
                weight = "normal"
            if weight == "key" and kind not in ("milestone", "pivot"):
                weight = "normal"  # Key marks turning points only; the AI marked too many.
            plan["trace"].append({"node_id": node["id"], "summary": text, "kind": kind, "absorb": take,
                                  "importance": "key" if kind == "milestone" else weight})

    phases = {}
    for item in task.get("phases", []):
        phases[alias(item["id"])] = item
        phases[item["id"]] = item
    for index, raw in enumerate(_list(delta.get("phases"), "phases", errors)):
        name = "phases[%d]" % index
        if not isinstance(raw, dict):
            errors.append(name + " must be an object")
            continue
        extra = set(raw) - {"id", "title", "state", "steps"}
        if extra:
            errors.append(name + " has unknown fields: " + ", ".join(sorted(extra)))
        identifier = raw.get("id")
        if isinstance(identifier, str) and identifier in phases:
            phase_id, existing = phases[identifier]["id"], phases[identifier]
        elif isinstance(identifier, str) and identifier.startswith("new:") and 4 < len(identifier) <= 80:
            phase_id, existing = "phase_" + uuid.uuid5(uuid.NAMESPACE_URL, task["id"] + ":" + identifier).hex, None
        else:
            errors.append(name + " id must be a p id from the card, or new:<short-english-id>")
            continue
        title = _string(raw.get("title"), name + ".title", errors, 60, required=existing is None)
        state = raw.get("state", "done")
        if state not in ("active", "done"):
            errors.append(name + " state must be active or done")
            continue
        steps = []
        for ref in _list(raw.get("steps"), name + ".steps", errors):
            step = nodes.get(ref) if isinstance(ref, str) else None
            if step is None or step["id"] in absorbed:
                errors.append(name + ".steps refers to an unknown or merged step %s" % ref)
                continue
            steps.append(step["id"])
        locked = existing is not None and existing.get("summary_source") == "manual"
        plan["phases"].append({"id": phase_id, "title": None if locked else (title or (existing or {}).get("title")),
                               "state": state, "steps": steps, "new": existing is None})
    _validate_review(delta, task, plan, errors)
    if errors:
        raise CheckpointRejected(errors)
    if not (plan["fields"] or plan["decisions"] or plan["revoke"] or plan["reword"] or plan["work"] or plan["trace"]
            or plan["extra_steps"] or plan.get("review") or plan.get("next_owner")
            or plan["squash"] or plan["phases"] or plan.get("stages")):
        raise CheckpointRejected(["the update is empty; when nothing changed, just skip it"])
    return plan


def _list(value, name, errors):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 40:
        errors.append(name + " must be an array of at most 40 items")
        return []
    return value


def _node(reference, nodes, errors, name):
    if reference is None:
        return None
    node = nodes.get(reference) if isinstance(reference, str) else None
    if node is None:
        errors.append(name + " turn refers to an unknown turn %s" % reference)
        return None
    return node["id"]


# ----------------------------------------------------------- application

def apply(connection, store, task_id, delta, via, harness=None, session_id=None, turn_id=None,
          current_node=None, title_mode="ai"):
    """Validate and apply inside the caller's write transaction.

    Returns {"outcome": "applied"|"duplicate"|"rejected", "errors": [...], "changes": {...}}.
    A rejected checkpoint is recorded (for the AI's feedback) and changes nothing.
    """
    # The same JSON in another turn is a new update, not a duplicate.
    key = digest({"delta": delta, "task": task_id, "turn": current_node})
    delta_key = digest(delta)
    previous = connection.execute("SELECT outcome,errors_json,changes_json FROM trace_checkpoints WHERE task_id=? AND digest=?",
                                  (task_id, key)).fetchone()
    if previous and previous["outcome"] == "applied":
        return {"outcome": "duplicate", "errors": [], "changes": json.loads(previous["changes_json"]), "digest": key}
    task = store._full_task(connection, task_id)
    timestamp = _now()
    if via != "background" and not task["pinned"] and _scope(store) == "pinned":
        # Only pinned tasks are kept by AI; this one is just listed.
        connection.execute("""INSERT OR IGNORE INTO trace_checkpoints(id,task_id,digest,via,harness,session_id,turn_id,
            payload_json,outcome,errors_json,created_at,delta_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("checkpoint_" + uuid.uuid4().hex, task_id, "untracked:" + uuid.uuid4().hex, via, harness, session_id, turn_id,
             "{}", "untracked", "[]", timestamp, digest(delta)))
        return {"outcome": "untracked", "errors": [], "changes": {}, "digest": key}
    record = lambda outcome, errors, changes: connection.execute(
        """INSERT INTO trace_checkpoints(id,task_id,digest,via,harness,session_id,turn_id,payload_json,outcome,errors_json,changes_json,created_at,delta_digest)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(task_id,digest) DO UPDATE SET outcome=excluded.outcome,
           errors_json=excluded.errors_json,changes_json=excluded.changes_json,via=excluded.via,created_at=excluded.created_at""",
        ("checkpoint_" + uuid.uuid4().hex, task_id, key, via, harness, session_id, turn_id,
         json.dumps(delta, ensure_ascii=False), outcome, json.dumps(errors, ensure_ascii=False),
         json.dumps(changes, ensure_ascii=False), timestamp, delta_key))
    try:
        plan = validate(delta, task, current_node)
    except CheckpointRejected as error:
        record("rejected", error.errors, {})
        return {"outcome": "rejected", "errors": error.errors, "changes": {}, "digest": key}
    changes = _apply_plan(connection, store, task, plan, timestamp, current_node, title_mode)
    notes = lint(plan, store._full_task(connection, task_id))
    if notes:
        changes["notes"] = notes  # Shown to the AI now and on the next card; never blocks.
    record("applied", [], changes)
    fold(connection, task_id)
    store._touch(connection, task_id)
    return {"outcome": "applied", "errors": [], "changes": changes, "digest": key}


def _apply_plan(connection, store, task, plan, timestamp, current_node, title_mode):
    task_id = task["id"]
    changes = {}
    locks = set(task["manual_fields"])
    suggestions = dict(task.get("ai_suggestions") or {})
    updates = {}
    title = plan["fields"].pop("title", None)
    if title:
        updates["ai_title"] = title
        if task["title_source"] == "user":
            # A person's name stays; a real topic shift surfaces as a suggestion.
            if plan["topic"] == "shifted" and title != task["title"]:
                updates["suggestion_title"] = title
                updates["suggestion_reason"] = plan["topic_note"] or "任务主题已变化"
                changes["title_suggested"] = title
        else:
            updates["title"] = title
            changes["title"] = title
    for field, value in plan["fields"].items():
        if field in locks:
            changes.setdefault("kept_fixed", []).append(field)  # The person fixed this text.
        elif value != task[field]:
            updates[field] = value
            changes.setdefault("fields", []).append(field)
    if plan.get("stages") is not None:
        stages = merge_stages(task.get("stages") or [], plan["stages"], timestamp)
        if stages != (task.get("stages") or []):
            updates["stages_json"] = json.dumps(stages, ensure_ascii=False)
            changes["stages"] = [item["title"] for item in stages]
    updates["ai_suggestions_json"] = json.dumps(suggestions, ensure_ascii=False)
    updates["summarized_at"] = timestamp
    connection.execute("UPDATE tasks SET " + ",".join(k + "=?" for k in updates) + " WHERE id=?",
                       list(updates.values()) + [task_id])

    position = connection.execute("SELECT COALESCE(MAX(position),0) FROM trace_decisions WHERE task_id=?", (task_id,)).fetchone()[0]
    for record in plan["decisions"]:
        position += 1
        node, created = record["node"], _node_time(connection, record["node"]) or timestamp
        if record["merged"]:
            # A merged topic sits where the latest of its merged decisions was, not at this turn.
            from store import merge_place
            place = merge_place(connection, task_id, record["merged"])
            if place[1]:
                node, created = place
        connection.execute("""INSERT INTO trace_decisions(id,task_id,statement,rationale,alternatives_json,evidence_json,
            supersedes_json,superseded_by,created_at,updated_at,position,basis,node_id,refines_json,category)
            VALUES (?,?,?,?,?,?,?,NULL,?,?,?,?,?,?,?)""", (
            record["id"], task_id, record["statement"], record["rationale"],
            json.dumps(record["alternatives"], ensure_ascii=False), json.dumps(_evidence(connection, record["node"]), ensure_ascii=False),
            json.dumps(record["supersedes"]), created, timestamp, position,
            record["basis"], node, json.dumps(record["refines"]), record["category"]))
        changes.setdefault("decisions", []).append(record["statement"])
    for record in plan["decisions"]:
        for previous in record["supersedes"]:
            connection.execute("UPDATE trace_decisions SET superseded_by=?,merged=?,updated_at=? WHERE id=? AND task_id=?",
                               (record["id"], int(previous in record["merged"]), timestamp, previous, task_id))
    for item in plan["revoke"]:
        connection.execute("UPDATE trace_decisions SET revoked_reason=?,updated_at=? WHERE id=? AND task_id=?",
                           (item["reason"], timestamp, item["id"], task_id))
        changes.setdefault("revoked", []).append(item["id"])
    for item in plan["reword"]:
        connection.execute("UPDATE trace_decisions SET statement=?,rationale=?,category=?,updated_at=? WHERE id=? AND task_id=?",
                           (item["text"], item["why"], item["category"], timestamp, item["id"], task_id))
        changes.setdefault("reworded", []).append(item["id"])

    work_position = connection.execute("SELECT COALESCE(MAX(position),0) FROM trace_work_items WHERE task_id=?", (task_id,)).fetchone()[0]
    for item in plan["work"]:
        evidence = json.dumps(_evidence(connection, item["node"]), ensure_ascii=False)
        if item["new"]:
            work_position += 1
            connection.execute("""INSERT INTO trace_work_items(id,task_id,text,state,evidence_json,reopen_reason,created_at,updated_at,
                basis,note,node_id,position) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (
                item["id"], task_id, item["text"], item["state"], evidence, "", timestamp, timestamp,
                item["basis"], item["note"], item["node"], work_position))
        else:
            connection.execute("""UPDATE trace_work_items SET text=?,state=?,basis=?,note=?,
                reopen_reason=CASE WHEN ?='done' THEN '' WHEN ?<>'' THEN ? ELSE reopen_reason END,
                evidence_json=CASE WHEN state<>? THEN ? ELSE evidence_json END,
                node_id=CASE WHEN state<>? THEN COALESCE(?,node_id) ELSE node_id END,updated_at=? WHERE id=?""", (
                item["text"], item["state"], item["basis"], item["note"], item["state"], item["reopen"], item["reopen"],
                item["state"], evidence, item["state"], item["node"], timestamp, item["id"]))
        if item["previous"] != item["state"]:
            changes.setdefault("work", []).append("%s→%s" % (item["text"], item["state"]))

    by_id = {node["id"]: node for node in task["nodes"]}
    described, gone = set(), set()
    for entry in plan["trace"]:
        node = by_id[entry["node_id"]]
        described.add(node["id"])
        if node["summary_source"] != "manual":  # A person's wording for this step stays.
            kind = "decision" if node["kind"] == "decision" else entry["kind"]
            connection.execute("UPDATE nodes SET summary=?,kind=?,importance=?,summary_source='ai',summarized_at=? WHERE id=?",
                               (entry["summary"], kind, entry["importance"], timestamp, node["id"]))
        if entry["absorb"]:
            _absorb(connection, node["id"], entry["absorb"])
            gone.update(entry["absorb"])
            changes.setdefault("absorbed", 0)
            changes["absorbed"] += len(entry["absorb"])
    for group in plan["squash"]:
        keep, rest = group["node_ids"][0], group["node_ids"][1:]
        _absorb(connection, keep, rest)
        gone.update(rest)
        described.add(keep)
        connection.execute("UPDATE nodes SET summary=?,kind=?,importance=?,summary_source='ai',summarized_at=?,folded_json='[]' WHERE id=?",
                           (group["summary"], group["kind"], group["importance"], timestamp, keep))
        changes.setdefault("squashed", 0)
        changes["squashed"] += len(rest)
    if plan["topic"] == "shifted":
        target = current_node or (task["nodes"][-1]["id"] if task["nodes"] else None)
        if (target and target not in gone and not any(e["kind"] == "pivot" for e in plan["trace"])
                and by_id.get(target, {}).get("summary_source") != "manual"):
            connection.execute("UPDATE nodes SET kind='pivot',importance='key',summary=?,summary_source='ai',summarized_at=? WHERE id=?",
                               (clip("转向：" + plan["topic_note"], 100), timestamp, target))
        changes["topic"] = plan["topic_note"]
    # Rounds the AI has now seen but did not place belong to the step they
    # happened in: absorb them into the nearest earlier step, so the path
    # grows by steps, not by rounds.
    anchor = max((by_id[n]["created_at"] for n in (described | ({current_node} if current_node in by_id else set())) - gone),
                 default=None)
    # Recall-card updates (goal, status, next, stages) leave the turns alone: one per turn, the conversation itself.
    if anchor and (plan["trace"] or plan["squash"] or plan.get("extra_steps")):
        rows = connection.execute("""SELECT * FROM nodes WHERE task_id=? AND deleted_at IS NULL ORDER BY created_at,position""", (task_id,)).fetchall()
        step = None
        for row in rows:
            if row["created_at"] > anchor:
                break
            pending = row["summarized_at"] is None and row["summary_source"] == "capture" and row["id"] not in described
            if not pending:
                if row["kind"] != "decision":
                    step = row["id"]
                continue
            if step is not None and not row["pinned"]:
                _absorb(connection, step, [row["id"]])
                changes.setdefault("absorbed", 0)
                changes["absorbed"] += 1
            else:
                connection.execute("UPDATE nodes SET summarized_at=?,importance='minor' WHERE id=?", (timestamp, row["id"]))
    for phase in plan["phases"]:
        if phase["new"]:
            connection.execute("""INSERT INTO trace_phases(id,task_id,title,state,summary_source,created_at,updated_at)
                VALUES (?,?,?,?,'ai',?,?)""", (phase["id"], task_id, phase["title"] or "阶段", phase["state"], timestamp, timestamp))
        else:
            connection.execute("UPDATE trace_phases SET title=COALESCE(?,title),state=?,updated_at=? WHERE id=? AND task_id=?",
                               (phase["title"], phase["state"], timestamp, phase["id"], task_id))
        for step_id in phase["steps"]:
            connection.execute("UPDATE nodes SET phase_id=? WHERE id=? AND task_id=?", (phase["id"], step_id, task_id))
        changes.setdefault("phases", []).append(phase["title"] or phase["id"])
    for index, step in enumerate(plan["extra_steps"], 1):
        after = connection.execute("SELECT created_at FROM nodes WHERE id=?", (step["after"],)).fetchone()
        if after is None:
            continue
        try:  # Just after the turn it came from, in the order given.
            moment = (datetime.fromisoformat(after["created_at"].replace("Z", "+00:00")) + timedelta(microseconds=index)).isoformat()
        except ValueError:
            moment = after["created_at"]
        free = connection.execute("SELECT COALESCE(MAX(position),0)+1 FROM nodes WHERE task_id=?", (task_id,)).fetchone()[0]
        connection.execute("""INSERT INTO nodes(id,task_id,summary,kind,pinned,position,created_at,summary_source,importance,summarized_at)
            VALUES (?,?,?,?,0,?,?,'ai',?,?)""", ("node_" + uuid.uuid4().hex, task_id, step["summary"], step["kind"], free,
                                               moment, step["importance"], timestamp))
        changes.setdefault("steps_added", 0)
        changes["steps_added"] += 1
    if plan.get("next_owner"):
        connection.execute("UPDATE tasks SET next_owner=? WHERE id=?", (plan["next_owner"], task_id))
    if plan.get("review") is not None:
        for category in ("practice", "product"):
            for decision_id in plan["review"][category]:
                connection.execute("UPDATE trace_decisions SET category=?,updated_at=? WHERE id=? AND task_id=?",
                                   (category, timestamp, decision_id, task_id))
        connection.execute("UPDATE tasks SET last_review_at=? WHERE id=?", (timestamp, task_id))
        changes["reviewed"] = True
    if gone or plan["squash"] or plan["extra_steps"]:
        _renumber(connection, task_id)
    return changes


def _absorb(connection, target_id, node_ids):
    """Merge rounds or steps into one step; every source and read flag is kept."""
    for node_id in node_ids:
        if node_id == target_id:
            continue
        row = connection.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
        if row is None:
            continue
        for table in ("sources", "capture_turns"):
            try:
                connection.execute("UPDATE " + table + " SET node_id=? WHERE node_id=?", (target_id, node_id))
            except Exception:
                pass  # capture_turns does not exist in a bare store.
        connection.execute("UPDATE trace_decisions SET node_id=? WHERE node_id=?", (target_id, node_id))
        connection.execute("UPDATE trace_work_items SET node_id=? WHERE node_id=?", (target_id, node_id))
        connection.execute("UPDATE nodes SET created_at=MIN(created_at,?),phase_id=COALESCE(phase_id,?) WHERE id=?",
                           (row["created_at"], row["phase_id"], target_id))
        connection.execute("DELETE FROM nodes WHERE id=?", (node_id,))


def _renumber(connection, task_id):
    """Positions follow time; done in two passes to respect UNIQUE(task_id, position)."""
    rows = connection.execute("SELECT id FROM nodes WHERE task_id=? ORDER BY created_at,position", (task_id,)).fetchall()
    for index, row in enumerate(rows, 1):
        connection.execute("UPDATE nodes SET position=? WHERE id=?", (-index, row["id"]))
    connection.execute("UPDATE nodes SET position=-position WHERE task_id=?", (task_id,))


def _node_time(connection, node_id):
    if not node_id:
        return None
    row = connection.execute("SELECT created_at FROM nodes WHERE id=?", (node_id,)).fetchone()
    return row["created_at"] if row else None


def _evidence(connection, node_id):
    """Link a record to the round it came from, so the UI can open that source."""
    if not node_id:
        return []
    rows = connection.execute("SELECT id,excerpt,created_at FROM sources WHERE node_id=? ORDER BY sequence", (node_id,)).fetchall()
    return [{"id": "source:" + row["id"], "source_id": row["id"], "node_id": node_id, "kind": "source",
             "quote": "", "text": clip(row["excerpt"], 600), "created_at": row["created_at"]} for row in rows]


# ----------------------------------------------------------------- folding

def fold(connection, task_id):
    """Merge runs of read, unimportant progress into one expandable point.

    Never folds: unread sources, the newest KEEP_RECENT points, the first
    point (the original request), pinned or manually worded points, decision /
    milestone / pivot / issue points, points anchoring a decision or work
    item, or points not yet looked at by an AI unless already read.
    """
    nodes = connection.execute("SELECT * FROM nodes WHERE task_id=? AND deleted_at IS NULL ORDER BY position", (task_id,)).fetchall()
    if len(nodes) <= KEEP_RECENT + 2:
        return 0
    unread = {row[0] for row in connection.execute("SELECT DISTINCT node_id FROM sources WHERE task_id=? AND is_read=0", (task_id,))}
    sourced = {row[0] for row in connection.execute("SELECT DISTINCT node_id FROM sources WHERE task_id=?", (task_id,))}
    anchored = {row[0] for row in connection.execute(
        "SELECT node_id FROM trace_decisions WHERE task_id=? AND node_id IS NOT NULL UNION SELECT node_id FROM trace_work_items WHERE task_id=? AND node_id IS NOT NULL",
        (task_id, task_id))}
    visible = len(nodes)
    normal_ok = visible > NORMAL_FOLD_AFTER

    def eligible(index, row):
        if index == 0 or index >= len(nodes) - KEEP_RECENT:
            return False
        if row["pinned"] or row["summary_source"] == "manual":
            return False
        # Minor problems (e.g. the same blocker reported again) may fold too.
        if row["kind"] != "progress" and not (row["kind"] == "issue" and row["importance"] == "minor"):
            return False
        if row["id"] in unread or row["id"] in anchored or row["id"] not in sourced:
            return False
        if row["importance"] == "key":
            return False
        # Only what an AI has already looked at may fold: raw rounds folded
        # earlier would hide their content from the next summary.
        if row["summarized_at"] is None and not (row["kind"] == "issue" and row["importance"] == "minor"):
            return False
        return row["importance"] == "minor" or normal_ok

    runs, current = [], []
    for index, row in enumerate(nodes):
        if eligible(index, row):
            current.append(row)
        else:
            if len(current) >= 2:
                runs.append(current)
            current = []
    if len(current) >= 2:
        runs.append(current)
    folded = 0
    for run in runs:
        items = []
        for row in run:
            previous = json.loads(row["folded_json"] or "[]")
            items.extend(previous if previous else [{"summary": row["summary"], "created_at": row["created_at"]}])
        summary = clip("%d 条进展：%s" % (len(items), "；".join(clip(i["summary"], 36) for i in items[-3:])), 110)
        first = run[0]
        ids = [row["id"] for row in run]
        placeholders = ",".join("?" * len(ids))
        free = connection.execute("SELECT COALESCE(MAX(position),0)+1 FROM nodes WHERE task_id=?", (task_id,)).fetchone()[0]
        connection.execute("UPDATE nodes SET position=? WHERE id=?", (free, first["id"]))
        new_id = "node_" + uuid.uuid4().hex
        connection.execute("""INSERT INTO nodes(id,task_id,summary,kind,pinned,position,created_at,summary_source,importance,summarized_at,folded_json)
            VALUES (?,?,?,'progress',0,?,?,'fold','minor',?,?)""",
                           (new_id, task_id, summary, first["position"], first["created_at"], _now(), json.dumps(items, ensure_ascii=False)))
        connection.execute("UPDATE sources SET node_id=? WHERE node_id IN (" + placeholders + ")", [new_id] + ids)
        try:
            connection.execute("UPDATE capture_turns SET node_id=? WHERE node_id IN (" + placeholders + ")", [new_id] + ids)
        except Exception:
            pass
        connection.execute("DELETE FROM nodes WHERE id IN (" + placeholders + ")", ids)
        folded += len(ids)
    return folded


def unfold(connection, node_id):
    """Split a folded point back into one point per captured round."""
    from heuristics import node_summary
    node = connection.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
    if node is None or node["summary_source"] != "fold":
        return 0
    sources = connection.execute("SELECT * FROM sources WHERE node_id=? ORDER BY created_at,sequence", (node_id,)).fetchall()
    free = connection.execute("SELECT COALESCE(MAX(position),0) FROM nodes WHERE task_id=?", (node["task_id"],)).fetchone()[0]
    for index, source in enumerate(sources, 1):
        turn = connection.execute("SELECT * FROM capture_turns WHERE source_id=?", (source["id"],)).fetchone()
        state = turn["state"] if turn else "awaiting_user"
        summary = node_summary(turn["prompt"], turn["response"], state) if turn else clip(source["excerpt"], 100)
        new_id = "node_" + uuid.uuid4().hex
        connection.execute("""INSERT INTO nodes(id,task_id,summary,kind,pinned,position,created_at,summary_source,importance,summarized_at)
            VALUES (?,?,?,?,0,?,?,'capture',?,NULL)""", (new_id, node["task_id"], summary or "进展",
                                                       "issue" if state == "failed" else "progress", free + index,
                                                       source["created_at"], "minor" if state == "failed" else "normal"))
        connection.execute("UPDATE sources SET node_id=? WHERE id=?", (new_id, source["id"]))
        if turn:
            connection.execute("UPDATE capture_turns SET node_id=? WHERE turn_key=?", (new_id, turn["turn_key"]))
    connection.execute("DELETE FROM nodes WHERE id=?", (node_id,))
    # Restore time order without breaking UNIQUE(task_id, position).
    rows = connection.execute("SELECT id FROM nodes WHERE task_id=? ORDER BY created_at,position", (node["task_id"],)).fetchall()
    for index, row in enumerate(rows, 1):
        connection.execute("UPDATE nodes SET position=? WHERE id=?", (-index, row["id"]))
    connection.execute("UPDATE nodes SET position=-position WHERE task_id=?", (node["task_id"],))
    return len(sources)
