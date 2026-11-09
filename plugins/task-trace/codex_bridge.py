#!/usr/bin/env python3
"""Read-only Codex app-server access; never starts or resumes a conversation.

Each operation owns an independent stdio process. Its loaded/runtime state is
not the desktop application's live state. Hook trust is inspected, never set.
"""
import argparse
import json
import math
import os
import queue
import shlex
import signal
import subprocess
import sys
import threading
import time


class BridgeError(RuntimeError):
    """Codex could not complete a read-only operation."""


class BridgeTimeout(BridgeError, TimeoutError):
    """The operation's total time budget expired."""


class BridgeRPCError(BridgeError):
    def __init__(self, method, error):
        self.method = method
        self.code = error.get("code")
        self.data = error.get("data")
        self.message = str(error.get("message", "Unknown RPC error"))
        super().__init__("%s: %s" % (method, self.message))


class AppServerClient:
    """Sequential JSONL client with a single deadline and process ownership."""

    READ_METHODS = frozenset({
        "initialize", "hooks/list", "thread/read", "thread/list",
        "thread/turns/list",
    })
    MAX_LINE_BYTES = 32 * 1024 * 1024

    def __init__(self, cwd=None, timeout=None, executable=None, discover_hooks=False):
        if timeout is None:
            timeout = os.environ.get("TASK_TRACE_CODEX_TIMEOUT", "20")
        try:
            timeout = float(timeout)
        except (TypeError, ValueError) as error:
            raise ValueError("Codex timeout must be a positive number") from error
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Codex timeout must be a positive number")
        self.deadline = time.monotonic() + timeout
        self.process = None
        self.reader = None
        self.closed = False
        self.messages = queue.Queue()
        self.sequence = 0
        self.process_group = os.name == "posix"
        env = dict(os.environ)
        env.pop("CODEX_THREAD_ID", None)
        env["TASK_TRACE_INTERNAL"] = "1"
        command = [executable or os.environ.get("TASK_TRACE_CODEX_BIN", "codex"),
                   "app-server", "--listen", "stdio://",
                   "-c", "features.hooks=" + ("true" if discover_hooks else "false")]
        try:
            self.process = subprocess.Popen(
                command, cwd=os.fspath(cwd) if cwd is not None else None,
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                bufsize=1, start_new_session=self.process_group,
            )
            self.reader = threading.Thread(target=self._read, daemon=True)
            self.reader.start()
            self.request("initialize", {
                "clientInfo": {"name": "task_trace_reader", "version": "0.1.0"},
                "capabilities": {"experimentalApi": True},
            })
            self._send({"method": "initialized"})
        except Exception as error:
            self.close()
            if isinstance(error, (BridgeError, ValueError)):
                raise
            raise BridgeError("Could not start Codex app-server: %s" % error) from error

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(self.MAX_LINE_BYTES + 1)
                if not line:
                    self.messages.put(("eof", None))
                    return
                if len(line) > self.MAX_LINE_BYTES:
                    raise BridgeError("Codex response exceeded the JSONL size limit")
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except ValueError as error:
                    raise BridgeError("Codex returned invalid JSONL") from error
                if not isinstance(message, dict):
                    raise BridgeError("Codex returned a non-object JSONL message")
                self.messages.put(("message", message))
        except Exception as error:
            self.messages.put(("error", error))

    def _send(self, message):
        if self.closed or self.process is None:
            raise BridgeError("Codex client is closed")
        try:
            self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise BridgeError("Codex app-server input closed") from error

    def request(self, method, params=None):
        if method not in self.READ_METHODS:
            raise ValueError("This client permits only read-only methods")
        if time.monotonic() >= self.deadline:
            raise BridgeTimeout("Timed out waiting for %s" % method)
        self.sequence += 1
        request_id = self.sequence
        message = {"id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        while True:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise BridgeTimeout("Timed out waiting for %s" % method)
            try:
                kind, response = self.messages.get(timeout=remaining)
            except queue.Empty as error:
                raise BridgeTimeout("Timed out waiting for %s" % method) from error
            if kind == "eof":
                raise BridgeError("Codex app-server exited before answering %s" % method)
            if kind == "error":
                raise BridgeError("Could not read Codex response: %s" % response) from response
            if "method" in response:
                if "id" in response:
                    # A read-only client never performs host actions or approvals.
                    self._send({"id": response["id"], "error": {
                        "code": -32601, "message": "Read-only client does not handle server requests",
                    }})
                continue
            if response.get("id") != request_id:
                continue
            if "error" in response:
                error = response["error"]
                if not isinstance(error, dict):
                    raise BridgeError("Codex returned an invalid RPC error")
                raise BridgeRPCError(method, error)
            if "result" not in response:
                raise BridgeError("Codex returned a response without a result")
            return response["result"]

    def _stop(self, force=False):
        if self.process_group:
            try:
                __import__('portable').end_process_group(self.process, force)
                return
            except ProcessLookupError:
                return
            except OSError:
                pass
        if force:
            self.process.kill()
        else:
            self.process.terminate()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.process is None:
            return
        try:
            self._stop()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._stop(force=True)
                self.process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            if self.reader is not None:
                self.reader.join(timeout=1)
            for stream in (self.process.stdin, self.process.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def _object(value, context):
    if not isinstance(value, dict):
        raise BridgeError("Invalid %s response" % context)
    return value


def _rows(value, context):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise BridgeError("Invalid %s list" % context)
    return value


def _next_cursor(result, seen):
    cursor = result.get("nextCursor")
    if cursor is None:
        return None
    if not isinstance(cursor, str) or not cursor or cursor in seen:
        raise BridgeError("Codex returned an invalid or repeated pagination cursor")
    seen.add(cursor)
    return cursor


def inspect_hooks(cwd=None):
    """Inspect Task Trace plugin/user definitions; never starts a session hook."""
    with AppServerClient(cwd=cwd, discover_hooks=True) as client:
        params = {"cwds": [os.path.abspath(os.fspath(cwd))]} if cwd is not None else {}
        result = _object(client.request("hooks/list", params), "hooks/list")
        definitions, errors, warnings = [], [], []
        for entry in _rows(result.get("data"), "hooks/list"):
            errors.extend(entry.get("errors") or [])
            warnings.extend(entry.get("warnings") or [])
            for hook in _rows(entry.get("hooks"), "hooks"):
                plugin_id = hook.get("pluginId")
                is_plugin = isinstance(plugin_id, str) and plugin_id.split("@", 1)[0] == "task-trace"
                try:
                    command = shlex.split(hook.get("command") or "")
                except ValueError:
                    command = []
                # Ours wherever it lives (source checkout or the runtime copy):
                # <python> …/task-trace/collector.py, without touching the file system.
                script = command[1] if len(command) >= 2 else ""
                is_user = (hook.get("source") == "user" and os.path.basename(script) == "collector.py"
                           and os.path.basename(os.path.dirname(script)) == "task-trace")
                if is_plugin or is_user:
                    definitions.append(dict(hook))
        active = [hook for hook in definitions if hook.get("enabled") is not False]
        statuses = {hook.get("trustStatus", "unknown") for hook in active}
        if not definitions:
            trust = "unknown" if errors else "absent"
        elif not active:
            trust = "disabled"
        elif "modified" in statuses:
            trust = "modified"
        elif "untrusted" in statuses:
            trust = "untrusted"
        elif statuses.issubset({"trusted", "managed"}):
            trust = "trusted"
        else:
            trust = "unknown" if len(statuses) == 1 else "mixed"
        return {"configured": bool(definitions), "trust": trust,
                "hook_count": len(definitions), "definitions": definitions,
                "errors": errors, "warnings": warnings}


def read_history(thread_id):
    """Read stored turns in chronological order, without loading a live thread."""
    if not isinstance(thread_id, str) or not thread_id.strip():
        raise ValueError("thread_id must be a non-empty string")
    with AppServerClient() as client:
        result = _object(client.request("thread/read", {"threadId": thread_id}), "thread/read")
        thread = dict(_object(result.get("thread"), "thread"))
        thread.pop("turns", None)
        turns, cursor, seen = [], None, set()
        try:
            while True:
                params = {"threadId": thread_id, "limit": 100,
                          "sortDirection": "asc", "itemsView": "full"}
                if cursor is not None:
                    params["cursor"] = cursor
                page = _object(client.request("thread/turns/list", params), "thread/turns/list")
                turns.extend(_rows(page.get("data"), "turns"))
                cursor = _next_cursor(page, seen)
                if cursor is None:
                    break
        except BridgeRPCError as error:
            # Older hosts lack pagination or its newer parameters. Never hide
            # permission, missing-thread, or transport failures as compatibility.
            if error.code not in (-32601, -32602) or turns:
                raise
            result = _object(client.request("thread/read", {
                "threadId": thread_id, "includeTurns": True,
            }), "thread/read")
            legacy = dict(_object(result.get("thread"), "thread"))
            turns = _rows(legacy.pop("turns", None), "turns")
            thread = legacy
        return {"thread": thread, "turns": turns}


def list_recent_threads(limit=30):
    """List stored metadata for a future explicit user-selected history import."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer between 1 and 1000")
    with AppServerClient() as client:
        threads, cursor, seen = [], None, set()
        while len(threads) < limit:
            params = {"limit": min(100, limit - len(threads)),
                      "sortKey": "updated_at", "sortDirection": "desc",
                      "useStateDbOnly": True}
            if cursor is not None:
                params["cursor"] = cursor
            page = _object(client.request("thread/list", params), "thread/list")
            for row in _rows(page.get("data"), "threads"):
                metadata = dict(row)
                metadata.pop("turns", None)
                threads.append(metadata)
            cursor = _next_cursor(page, seen)
            if cursor is None:
                break
        return threads[:limit]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-hooks", action="store_true", required=True,
                        help="Inspect installed Task Trace hooks without running them")
    parser.add_argument("--cwd", default=None)
    args = parser.parse_args(argv)
    try:
        report = inspect_hooks(args.cwd)
    except (BridgeError, ValueError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
