#!/usr/bin/env python3
"""Local Task Trace service: hook inbox, summaries and desktop API."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import threading
from urllib.parse import urlsplit, parse_qs

import subprocess
import sys
import tempfile
import time

import capabilities
import runtime as runtime_copy
from codex_bridge import inspect_hooks
from events import EventStore
from importers import Importer
from server import Server
from settings import read_settings, update_settings
from store import Store
from summarizer import SummaryEngine, run_codex_summary
from titles import display_title, refresh_codex_titles

VERSION = "0.7.1"
try:  # Written by the app build; absent when run from the source folder.
    BUILD = (Path(__file__).with_name("BUILD")).read_text().strip()
except OSError:
    BUILD = ""


class Companion:
    def __init__(self, data_dir=None, runner=None, hook_inspector=None):
        self.store = Store(data_dir)
        self.events = EventStore(store=self.store)
        self.events.stats()  # Finish schema initialization before HTTP threads start.
        self.stop = threading.Event()
        self.summaries = SummaryEngine(self.store, runner or (lambda task, directory: run_codex_summary(task, directory, cancel=self.stop)))
        self.inspector = hook_inspector or inspect_hooks
        self.hooks = {"configured": False, "trust": "unknown", "hook_count": 0}
        self.capture_error = None
        self.worker_error = None
        self.import_error = None
        self.workers = []
        self.importer = Importer(self.events, home=os.environ.get("TASK_TRACE_HOME") or None)
        self._harnesses = None

    def enrich(self, task, runtime=None, summaries=None, title_mode=None, language=None):
        runtime = self.events.task_runtime() if runtime is None else runtime
        summaries = self.summaries.state() if summaries is None else summaries
        enriched = {**task, "runtime_state": "idle", "summary_state": "not_summarized",
                    **runtime.get(task["id"], {}), **summaries.get(task["id"], {})}
        captured = enriched.pop("visibility", None) if task["id"] in runtime else None
        choice = task.get("visibility", "auto")
        enriched["visibility"] = choice
        enriched["capture_visibility"] = captured
        enriched["automated"] = captured == "automated"
        enriched["hidden"] = choice == "hidden" or (choice == "auto" and captured in ("automated", "empty", "scratch", "archived"))
        if title_mode is None or language is None:
            ai = read_settings(self.store.data_dir)["ai"]
            if title_mode is None:
                title_mode = ai["title_mode"]
            if language is None:
                language = ai.get("language", "")
        enriched = display_title(enriched, title_mode)
        if task["id"] in runtime:
            enriched["jump"] = capabilities.jump_target(enriched.get("harness"), enriched.get("session_id") or enriched.get("thread_id"),
                                                        enriched.get("cwd"), enriched.get("origin"), language=language)
        return enriched

    def harnesses(self, runtime=None, tasks=None):
        if self._harnesses is None:
            self._harnesses = capabilities.detect(self.importer.capabilities(), self.hooks,
                                                  expected=runtime_copy.runtime_dir(self.store.data_dir) / "collector.py")
        if runtime is None:
            return self._harnesses
        # Session counts per tool: all captured sessions, and those shown in the list.
        hidden = {t["id"]: t["hidden"] for t in tasks or []}
        result = []
        last_hook = self.events.last_hook_events()
        for item in self._harnesses:
            sessions = [task_id for task_id, info in runtime.items() if info.get("harness") == item["id"]]
            result.append(dict(item, sessions=len(sessions), visible_sessions=sum(1 for t in sessions if not hidden.get(t, True)),
                               last_hook_at=last_hook.get(item["id"])))
        known = {item["id"] for item in result}
        # Custom tools appear once they have sent hook events (old imports such as the Copilot app do not count).
        for harness in sorted({info.get("harness") for info in runtime.values()} - known - {None}):
            if not last_hook.get(harness):
                continue
            sessions = [task_id for task_id, info in runtime.items() if info.get("harness") == harness]
            result.append({"id": harness, "label": harness, "detected": True, "history": "unsupported", "history_files": 0,
                           "history_pending": 0, "history_error": None, "live_hooks": "installed", "session_ai": False,
                           "jump": "none", "verified": "custom", "sessions": len(sessions),
                           "visible_sessions": sum(1 for t in sessions if not hidden.get(t, True)),
                           "last_hook_at": last_hook.get(harness)})
        return result

    def state(self):
        settings = read_settings(self.store.data_dir)
        runtime, summaries = self.events.task_runtime(), self.summaries.state()
        mode = settings["ai"]["title_mode"]
        language = settings["ai"].get("language", "")
        tasks = [self.enrich(t, runtime, summaries, mode, language) for t in self.store.task_list()["tasks"]]
        states = list(summaries.values())
        data = {"tasks": tasks, "harnesses": self.harnesses(runtime, tasks),
                "capture": {**settings["capture"], **self.events.stats(), **self.hooks,
                            "error": self.capture_error or self.import_error},
                "ai": {**settings["ai"], "available": bool(shutil.which("codex") or shutil.which("claude")),
                       "running": sum(s["summary_state"] == "running" for s in states),
                       "pending": sum(s["summary_state"] == "queued" for s in states),
                       "error": self.worker_error or next((s["summary_error"] for s in states if s["summary_error"]), None)}}
        data["revision"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return data

    def call(self, request):
        if not isinstance(request.get("name"), str):
            raise ValueError("Expected a tool name")
        result = Server(store=self.store).call_tool(request["name"], request.get("arguments", {}))
        if request["name"] == "task_pin" and not result.get("isError") and request.get("arguments", {}).get("pinned") is True:
            self._start_tracking(request["arguments"].get("task_id"))
        if not result.get("isError"):
            content = result["structuredContent"]
            if content.get("task"):
                content["task"] = self.enrich(content["task"])
            if "tasks" in content:
                ai = read_settings(self.store.data_dir)["ai"]
                runtime, summaries = self.events.task_runtime(), self.summaries.state()
                content["tasks"] = [self.enrich(t, runtime, summaries, ai["title_mode"], ai.get("language", "")) for t in content["tasks"]]
            result["content"] = [{"type": "text", "text": json.dumps(content, ensure_ascii=False)}]
        return result

    def _start_tracking(self, task_id):
        """Pinning needs no action here: a live session's own AI receives the
        full card on its next message and catches up. Sessions without live
        hooks are listed only; Task Trace starts no model of its own."""
        return None

    def drain(self):
        result = self.events.process_pending()
        # A durable outbox bridges event processing and the independent model queue.
        scope = read_settings(self.store.data_dir)["ai"].get("scope", "pinned")
        pinned = {t["id"] for t in self.store.task_list()["tasks"] if t["pinned"]} if scope == "pinned" else None
        for item in self.events.pending_summaries():
            if pinned is None or item["task_id"] in pinned:
                self.summaries.queue(item["task_id"])
            self.events.acknowledge_summary(item["event_id"])
        return result

    def _capture_loop(self):
        while not self.stop.is_set():
            busy = False
            try:
                result = self.drain()
                busy = result["processed"] + result["deferred"] >= 100
                self.capture_error = "部分事件处理失败，原始记录已保留。" if result["failed"] else None
            except Exception as error:
                self.capture_error = str(error)[:300]
            # Keep draining a backlog (e.g. the first history import) without a pause.
            self.stop.wait(0.05 if busy else 1)

    def _import_loop(self):
        """Read new content from every detected harness's own session store."""
        first = True
        while not self.stop.is_set():
            try:
                totals = self.importer.scan(budget=20 if first else 3)
                self.import_error = None
                first = False
                if totals["pending"]:
                    self.stop.wait(0.2)
                    continue
            except Exception as error:
                self.import_error = ("读取会话记录失败：" + str(error))[:300]
            self.stop.wait(5)

    def open_session(self, task_id):
        """Open the task's original session in its host (session granularity)."""
        task = self.enrich(self.store.task_get(task_id)["task"])
        target = task.get("jump")
        if not target:
            raise ValueError("这个来源没有可用的跳转入口。")
        import portable
        portable.open_terminal(target["command"], Path(self.store.data_dir) / "open-session")
        return {"opened": "terminal"}

    def storage(self):
        directory = Path(self.store.data_dir)
        database = sum(p.stat().st_size for p in directory.glob("task-trace.sqlite3*") if p.is_file())
        backups = sorted((p for p in (directory / "backups").glob("*.sqlite3") if p.is_file()),
                         key=lambda p: p.stat().st_mtime, reverse=True)
        return {"path": str(directory.resolve()), "database_bytes": database,
                "backups": [{"name": p.name, "bytes": p.stat().st_size, "modified": p.stat().st_mtime} for p in backups],
                "backup_bytes": sum(p.stat().st_size for p in backups)}

    def prune_backups(self):
        """Explicit user action: keep only the newest backup file."""
        directory = Path(self.store.data_dir) / "backups"
        backups = sorted((p for p in directory.glob("*.sqlite3") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
        freed = 0
        for path in backups[1:]:
            freed += path.stat().st_size
            path.unlink()
        return {"removed": max(0, len(backups) - 1), "freed_bytes": freed, **self.storage()}

    def _say(self, zh, en):
        return en if read_settings(self.store.data_dir)["ai"].get("language") == "en" else zh

    def integration(self):
        """What a person needs to connect a tool Task Trace does not list (Settings → Add another tool)."""
        target = runtime_copy.runtime_dir(self.store.data_dir)
        return {"python": runtime_copy.python_launcher(), "collector": str(target / "collector.py"),
                "inbox": str(Path(self.store.data_dir).resolve() / "inbox"),
                "events": ["SessionStart", "UserPromptSubmit", "PreToolUse", "Stop", "SessionEnd"]}

    def redetect(self):
        """Look again for installed tools and their hook state (after installing a tool, say)."""
        self._harnesses = None
        return {"harnesses": self.harnesses()}

    def set_hooks(self, harness, enabled):
        """Settings switch: turning on detects the tool, then merges our hooks; off removes them.

        Explicit user action only. The tool's config file is backed up before
        any change; other settings in it are preserved; host trust is never set.
        """
        spec = capabilities.HARNESSES.get(harness)
        if not spec or not spec.get("hooks"):
            raise ValueError(self._say("还不能为这个工具安装 hooks。", "Hooks cannot be installed for this tool yet."))
        from harness_config import configure, unconfigure, default_config
        self._harnesses = None
        found = next((h for h in self.harnesses() if h["id"] == harness), None)
        destination = default_config(harness)
        if enabled:
            if not found or not found["detected"]:
                raise ValueError(self._say(
                    "本机没有找到 %s，未能启用。安装后点「重新检测」再试。" % spec["label"],
                    "%s was not found on this computer, so it was not enabled. Install it, then choose Detect again." % spec["label"]))
            target = runtime_copy.sync(self.store.data_dir)
            try:
                result = configure(destination, harness, apply=True,
                                   collector=target / "collector.py", python=runtime_copy.python_launcher())
                if harness == "kilo":
                    from harness_config import kilo_permission
                    kilo_permission(target / "collector.py", True)
            except (OSError, ValueError) as error:
                raise ValueError(self._say("启用失败：%s", "Could not enable: %s") % error)
            notes = {
                "codex": ("还需要在 Codex 里运行 /hooks，信任 Task Trace。", "In Codex, run /hooks and trust Task Trace to finish."),
                "trae": ("还需要在 Trae 的 设置 → Hooks 里打开 hooks。", "Also turn hooks on in Trae: Settings → Hooks."),
                "amp": ("在 Amp 里运行 plugins: reload，或重新打开 Amp。", "In Amp, run plugins: reload, or restart Amp."),
            }
            note = self._say(*notes.get(harness, ("新开的会话生效。", "Takes effect in new sessions.")))
        else:
            try:
                result = unconfigure(destination, harness, apply=True)
                if harness == "kilo":
                    from harness_config import kilo_permission
                    kilo_permission(runtime_copy.runtime_dir(self.store.data_dir) / "collector.py", False)
            except (OSError, ValueError) as error:
                raise ValueError(self._say("关闭失败：%s", "Could not disable: %s") % error)
            note = self._say("已移除 hooks；之后只读取会话记录。", "Hooks removed; only session history is read from now on.")
        self._harnesses = None
        return {"harness": harness, "enabled": enabled, "changed": result["changed"],
                "file": result["destination"], "backup": result.get("backup"), "note": note}

    def uninstall(self, delete_data):
        """Remove every hook and plugin Task Trace wrote, in every tool; optionally all local data.

        Explicit user action (Settings or menu). Hooks go first, so no tool keeps calling a
        collector that is about to disappear.
        """
        from harness_config import unconfigure, default_config
        import glob
        removed, failed, backups = [], [], []
        for harness in [h for h, spec in capabilities.HARNESSES.items() if spec.get("hooks")] + list(capabilities.RETIRED):
            try:
                destination = default_config(harness)
                result = unconfigure(destination, harness, apply=True)
                if result.get("changed"):
                    removed.append(harness)
                folder = destination if Path(destination).is_dir() else Path(destination).parent
                backups += glob.glob(str(folder / "*.task-trace-backup-*"))
            except Exception as error:  # Keep going; report what could not be removed.
                failed.append({"harness": harness, "error": str(error)[:200]})
        if delete_data and not failed:
            for path in backups:  # Copies of the tools' configs made by Task Trace (they may hold API keys).
                try:
                    Path(path).unlink()
                except OSError:
                    pass
            def purge():
                self.stop.set()
                shutil.rmtree(self.store.data_dir, ignore_errors=True)
                os._exit(0)
            threading.Timer(0.5, purge).start()  # After the reply is sent.
        self._harnesses = None
        return {"removed": removed, "failed": failed, "data_deleted": bool(delete_data and not failed)}

    def install_hooks(self, harness):
        return self.set_hooks(harness, True)

    def _summary_loop(self):
        while not self.stop.is_set():
            try:
                self.summaries.run_pending()
                self.worker_error = None
            except Exception as error:
                self.worker_error = str(error)[:300]
            self.stop.wait(1)

    def _hooks_loop(self):
        while not self.stop.is_set():
            try:
                # Run from the home folder: no access to project folders such as ~/Documents.
                result = self.inspector(cwd=str(Path.home()))
                # No command text or hashes are needed in the user interface.
                self.hooks = {k: result.get(k) for k in ("configured", "trust", "hook_count")}
                self.hooks["diagnostics"] = result.get("errors", [])
            except Exception as error:
                self.hooks = {"configured": False, "trust": "unknown", "hook_count": 0,
                              "diagnostics": [str(error)[:300]]}
            # Each check starts a Codex app-server process; trust rarely changes. Every tool is
            # re-detected on the same schedule (and at start, on "Detect again", after a switch).
            self._harnesses = None
            self.stop.wait(600)

    def _titles_loop(self):
        while not self.stop.is_set():
            try:
                if refresh_codex_titles(self.store):
                    self.events.refresh_auto_fields()
            except Exception:
                pass  # Keep the last known metadata if a host is unavailable.
            self.stop.wait(60)

    def start(self):
        try:
            runtime_copy.sync(self.store.data_dir)
        except OSError as error:
            self.capture_error = ("无法更新本机采集组件：" + str(error))[:300]
        # Host titles now come from the session stores the importer reads
        # (no per-minute Codex app-server process).
        for target in (self._capture_loop, self._import_loop, self._summary_loop, self._hooks_loop):
            worker = threading.Thread(target=target, daemon=True)
            worker.start()
            self.workers.append(worker)

    def close(self):
        self.stop.set()
        for worker in self.workers:
            worker.join(timeout=22)


def make_http_server(port=0, data_dir=None, companion=None):
    app = companion or Companion(data_dir)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _valid_host(self):
            return self.headers.get("Host") in {"127.0.0.1:%d" % self.server.server_port,
                                                "localhost:%d" % self.server.server_port}

        def _send(self, status, payload, content_type="application/json; charset=utf-8"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if not self._valid_host() or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self._send(403, {"error": "Local same-origin access only"})
            address = urlsplit(self.path)
            try:
                if address.path == "/api/health":
                    return self._send(200, {"service": "task-trace", "version": VERSION, "pid": os.getpid(), "build": BUILD})
                if address.path in ("/", "/index.html"):
                    return self._send(200, (Path(__file__).parent / "public/companion.html").read_bytes(), "text/html; charset=utf-8")
                if address.path == "/api/state":
                    data = app.state()
                    known = parse_qs(address.query).get("revision", [None])[0]
                    if known and known == data["revision"]:
                        # Nothing changed: skip sending and re-rendering ~400 tasks.
                        return self._send(200, {"revision": known, "unchanged": True})
                    return self._send(200, data)
                if address.path == "/api/settings":
                    return self._send(200, read_settings(app.store.data_dir))
                if address.path == "/api/integration":
                    return self._send(200, app.integration())
                if address.path == "/api/storage":
                    return self._send(200, app.storage())
                if address.path == "/api/activity":
                    task_id = parse_qs(address.query).get("task_id", [None])[0]
                    return self._send(200, {"events": app.events.list_events(task_id, 100)})
                return self._send(404, {"error": "Not found"})
            except Exception:
                return self._send(500, {"error": "读取失败；本机记录保留，请查看服务状态。"})

        def do_POST(self):
            if not self._valid_host() or self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
                return self._send(403, {"error": "Same-origin requests only"})
            if self.headers.get_content_type() != "application/json":
                return self._send(415, {"error": "JSON required"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size < 1 or size > 1024 * 1024:
                    return self._send(413, {"error": "Invalid request size"})
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise ValueError("Expected a JSON object")
                path = urlsplit(self.path).path
                if path == "/api/call":
                    return self._send(200, app.call(request))
                if path == "/api/settings":
                    return self._send(200, update_settings(request, app.store.data_dir))
                if path == "/api/open":
                    if set(request) != {"task_id"}:
                        raise ValueError("Expected task_id")
                    return self._send(200, app.open_session(request["task_id"]))
                if path == "/api/backups/prune":
                    if request != {"confirm": True}:
                        raise ValueError("Expected confirm: true")
                    return self._send(200, app.prune_backups())
                if path == "/api/install-hooks":
                    if set(request) != {"harness"}:
                        raise ValueError("Expected harness")
                    return self._send(200, app.install_hooks(request["harness"]))
                if path == "/api/hooks":
                    if set(request) != {"harness", "enabled"} or type(request["enabled"]) is not bool:
                        raise ValueError("Expected harness and enabled")
                    return self._send(200, app.set_hooks(request["harness"], request["enabled"]))
                if path == "/api/uninstall":
                    if set(request) != {"delete_data"} or type(request["delete_data"]) is not bool:
                        raise ValueError("Expected delete_data")
                    return self._send(200, app.uninstall(request["delete_data"]))
                if path == "/api/redetect":
                    return self._send(200, app.redetect())
                if path == "/api/summarize":
                    raise ValueError("Task Trace 不再自行启动模型；任务卡由会话里的 AI 维护，或由你手动编辑。")
                    if "task_id" not in request or set(request) - {"task_id", "now"}:
                        raise ValueError("Expected task_id")
                    now = request.get("now", False)
                    if type(now) is not bool:
                        raise ValueError("now must be true or false")
                    if now and not read_settings(app.store.data_dir)["ai"]["enabled"]:
                        raise ValueError("AI 归纳已关闭")
                    return self._send(200, {"queued": app.summaries.queue(request["task_id"], manual=True, now=now)})
                return self._send(404, {"error": "Not found"})
            except (ValueError, UnicodeDecodeError) as error:
                return self._send(400, {"error": str(error)[:300]})
            except Exception:
                return self._send(500, {"error": "本机服务处理失败；请重试。"})

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.companion = app
    return httpd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=62679)
    parser.add_argument("--data-dir")
    args = parser.parse_args()
    httpd = make_http_server(args.port, args.data_dir)
    def terminate(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    httpd.companion.start()
    print(json.dumps({"service": "task-trace", "version": VERSION, "url": "http://127.0.0.1:%d" % httpd.server_port}), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.companion.close()
        httpd.server_close()


if __name__ == "__main__":
    main()
