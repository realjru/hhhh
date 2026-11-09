#!/usr/bin/env python3
"""Inspect the installed plugin through Codex app-server, without starting a chat."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import queue
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Client:
    def __init__(self):
        self.process = subprocess.Popen(
            ["codex", "app-server", "--stdio"], cwd=str(ROOT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1,
        )
        self.messages = queue.Queue()
        self.sequence = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                self.messages.put(json.loads(line))
            except json.JSONDecodeError:
                pass

    def notify(self, method, params=None):
        request = {"method": method}
        if params is not None:
            request["params"] = params
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()

    def request(self, method, params=None, timeout=45):
        self.sequence += 1
        request = {"id": self.sequence, "method": method}
        if params is not None:
            request["params"] = params
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                message = self.messages.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError("Timed out waiting for " + method)
            if message.get("id") == self.sequence:
                if "error" in message:
                    raise RuntimeError(json.dumps(message["error"], ensure_ascii=False))
                return message.get("result")
        raise TimeoutError(method)

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime/host-probe.json")
    args = parser.parse_args()
    client = Client()
    report = {"plugin": "task-trace@inspiration-local", "checked_at_utc": datetime.now(timezone.utc).isoformat(), "new_chats_created": 0, "model_turns_started": 0}
    try:
        report["host"] = client.request("initialize", {"clientInfo": {"name": "task_trace_probe", "version": "0.1.0"}})
        client.notify("initialized")
        installed = client.request("plugin/installed", {"cwds": [str(ROOT)]})
        report["plugin_records"] = [r for r in walk(installed) if r.get("name") == "task-trace"]
        skills = client.request("skills/list", {"cwds": [str(ROOT)], "forceReload": True})
        report["skill_records"] = [r for r in walk(skills) if r.get("pluginId") == "task-trace@inspiration-local" and "path" in r]
        servers = client.request("mcpServerStatus/list", {"detail": "full"})
        matching = [r for r in walk(servers) if "tools" in r and ("task_trace" in r.get("name", "") or "task-trace" in str(r.get("pluginId", "")))]
        report["mcp_servers"] = []
        for server in matching:
            tools = server.get("tools", {})
            tool_items = list(tools.values()) if isinstance(tools, dict) else tools
            panel_tool = next((t for t in tool_items if t.get("name", "").endswith("open_task_panel")), None)
            record = {k: server.get(k) for k in ("name", "pluginId", "runtimeStatus", "toolsError", "serverCapabilities")}
            record["tool_names"] = [t.get("name") for t in tool_items]
            record["panel_metadata"] = panel_tool.get("_meta") if panel_tool else None
            record["resources"] = server.get("resources", [])
            try:
                response = client.request("mcpServer/resource/read", {"server": server["name"], "uri": "ui://task-trace/panel.html"})
                contents = [r for r in walk(response) if isinstance(r.get("text"), str) and r.get("uri") == "ui://task-trace/panel.html"]
                record["ui_resource"] = [{"mimeType": r.get("mimeType"), "bytes": len(r["text"].encode()), "sha256": hashlib.sha256(r["text"].encode()).hexdigest()} for r in contents]
            except Exception as error:
                record["ui_resource_error"] = str(error)
            report["mcp_servers"].append(record)
        report["native_panel_rendered"] = "not_verified"
    except Exception as error:
        report["probe_error"] = str(error)
    finally:
        client.close()
    expected_tools = {"task_create", "task_list", "task_get", "task_update", "task_record_progress", "task_merge_progress", "task_mark_read", "task_pin_node", "task_suggest_topic", "task_resolve_topic", "open_task_panel"}
    local_ui_hash = hashlib.sha256((ROOT / "plugins/task-trace/public/app.html").read_bytes()).hexdigest()
    servers = report.get("mcp_servers", [])
    report["checks"] = {
        "plugin_installed_and_enabled": any(p.get("installed") and p.get("enabled") for p in report.get("plugin_records", [])),
        "skill_enabled": any(s.get("enabled") for s in report.get("skill_records", [])),
        "all_tools_discovered": any(not s.get("toolsError") and expected_tools.issubset(s.get("tool_names", [])) for s in servers),
        "ui_metadata_discovered": any((s.get("panel_metadata") or {}).get("ui", {}).get("resourceUri") == "ui://task-trace/panel.html" for s in servers),
        "ui_resource_matches_source": any(r.get("mimeType") == "text/html;profile=mcp-app" and r.get("sha256") == local_ui_hash for s in servers for r in s.get("ui_resource", [])),
    }
    report["passed"] = not report.get("probe_error") and all(report["checks"].values())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
