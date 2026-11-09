"""Existing session titles, independent from editable Task Trace task names."""
from codex_bridge import AppServerClient, BridgeError
from store import _now


def display_title(task, mode):
    """Pick the name to show without destroying any stored name.

    Order: a person's own name; in "session" mode the host's session title;
    otherwise Task Trace's AI name, then the host's title (many hosts title
    sessions with their own model), then a provisional name derived from the
    first request, which the UI marks as provisional.
    """
    result = dict(task)
    session = result.get("session_title")
    session = session.strip() if isinstance(session, str) and session.strip() else None
    ai = result.get("ai_title")
    if result.get("title_source") == "user":
        result["title_display_source"] = "user"
    elif mode == "session" and session:
        result["title"], result["title_display_source"] = session, "session"
    elif ai:
        result["title"], result["title_display_source"] = ai, "ai"
    elif session:
        result["title"], result["title_display_source"] = session, "session"
    else:
        result["title_display_source"] = "provisional"
    # Kept for older clients: "session" when the shown name is the host's.
    if result["title_display_source"] == "session":
        result["title_source"] = "session"
    return result


def refresh_codex_titles(store, client_factory=AppServerClient):
    """Read metadata only for already captured sessions; never load/resume them."""
    with store._transaction() as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='capture_threads'").fetchone()
        if not exists:
            return 0
        rows = db.execute("SELECT task_id,COALESCE(thread_id,session_id) AS session_id FROM capture_threads WHERE harness='codex'").fetchall()
    if not rows:
        return 0
    found = []
    with client_factory(timeout=15) as client:
        for row in rows:
            if not row["session_id"]:
                continue
            try:
                result = client.request("thread/read", {"threadId": row["session_id"], "includeTurns": False})
            except BridgeError:
                continue
            if not isinstance(result, dict):
                continue
            thread = result.get("thread", {})
            if not isinstance(thread, dict):
                continue
            title = thread.get("name") or thread.get("title")
            if thread.get("id") == row["session_id"] and isinstance(title, str) and title.strip() and len(title) <= 500:
                found.append((title, _now(), row["task_id"]))
    with store._transaction(write=True) as db:
        for title, observed, task_id in found:
            db.execute("UPDATE capture_threads SET session_title=?,title_observed_at=? WHERE task_id=?", (title, observed, task_id))
    return len(found)
