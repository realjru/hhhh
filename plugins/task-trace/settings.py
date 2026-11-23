"""Small, atomic settings file shared by the collector and companion service."""
import copy
import json
import os
from pathlib import Path
import tempfile


def data_directory(value=None):
    from portable import default_data_dir
    return Path(value or os.environ.get("TASK_TRACE_DATA_DIR") or default_data_dir()).expanduser().resolve()


DEFAULTS = {"capture": {"enabled": True, "scope": "all", "roots": [],
                        # What Task Trace keeps of each turn's text: "prompts" (what the person typed), "all"
                        # (also the AI's reply) or "none". Applies to turns from now on.
                        "history": "prompts"},
            "ai": {"enabled": True, "title_mode": "ai", "summary_mode": "harness", "background_runner": "auto",
                   # "all": session AIs keep every tracked task's card; "pinned": only the tasks the person pinned.
                   "scope": "all",
                   # Language of the app and of the text session AIs write into task cards; "" until the person
                   # chooses on first launch (cards then follow each conversation's own language).
                   "language": ""}}


def _validate(value):
    if not isinstance(value, dict) or set(value) - {"capture", "ai"}:
        raise ValueError("Only capture and ai settings are supported")
    result = copy.deepcopy(DEFAULTS)
    for section, fields in value.items():
        if not isinstance(fields, dict) or set(fields) - set(result[section]):
            raise ValueError("Unknown settings in " + section)
        result[section].update(fields)
    for section in result:
        if type(result[section]["enabled"]) is not bool:
            raise ValueError("enabled must be true or false")
    if result["ai"]["title_mode"] not in ("ai", "session"):
        raise ValueError("title_mode must be ai or session")
    if result["ai"]["summary_mode"] not in ("harness", "background"):
        raise ValueError("summary_mode must be harness or background")
    if result["ai"]["language"] not in ("zh", "en", ""):
        raise ValueError("language must be zh or en")
    if result["ai"]["scope"] not in ("pinned", "all"):
        raise ValueError("scope must be pinned or all")
    if result["ai"]["background_runner"] not in ("auto", "claude-code", "codex"):
        raise ValueError("background_runner must be auto, claude-code or codex")
    capture = result["capture"]
    if capture["history"] not in ("prompts", "all", "none"):
        raise ValueError("history must be prompts, all or none")
    if capture["scope"] not in ("all", "projects"):
        raise ValueError("scope must be all or projects")
    if not isinstance(capture["roots"], list) or len(capture["roots"]) > 100:
        raise ValueError("roots must be an array of up to 100 project paths")
    roots = []
    for root in capture["roots"]:
        if not isinstance(root, str) or not root.strip() or not Path(root).expanduser().is_absolute():
            raise ValueError("Project roots must be absolute paths")
        from origins import normalize_path
        roots.append(normalize_path(root))
    capture["roots"] = list(dict.fromkeys(roots))
    return result


def read_settings(data_dir=None):
    path = data_directory(data_dir) / "settings.json"
    if not path.exists():
        return copy.deepcopy(DEFAULTS)
    return _validate(json.loads(path.read_text(encoding="utf-8")))


def update_settings(changes, data_dir=None):
    directory = data_directory(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if not isinstance(changes, dict) or set(changes) - {"capture", "ai"}:
        raise ValueError("Unknown settings section")
    with (directory / "settings.lock").open("a") as lock:
        from portable import lock as take_lock
        take_lock(lock)
        current = read_settings(directory)
        for section, fields in changes.items():
            if not isinstance(fields, dict):
                raise ValueError("Settings must be objects")
            current[section].update(fields)
        current = _validate(current)
        handle, temporary = tempfile.mkstemp(prefix="settings-", dir=str(directory))
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as output:
                json.dump(current, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, directory / "settings.json")
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return current
