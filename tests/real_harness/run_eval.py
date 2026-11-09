#!/usr/bin/env python3
"""Multi-round evaluation against REAL harness sessions (not part of unit tests).

Runs scripted user turns through `codex exec` / `codex exec resume` (the real
Codex CLI and model) with Task Trace's real hooks, an isolated data directory
and a running companion service, then snapshots the task card after every
turn. Reviewers judge the snapshots; this script asserts nothing about quality.

Headless runs are classified as scripted automation in normal use; the
evaluation sets TASK_TRACE_SCRIPTED_AS_INTERACTIVE=1 so they are treated like
a person's session. Costs real model usage.

    python3 tests/real_harness/run_eval.py --out .runtime/eval/run-1 [--only A,B]
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins/task-trace"
sys.path.insert(0, str(PLUGIN))
PORT = 62780


def api(path, body=None):
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path),
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % PORT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def call(name, **arguments):
    result = api("/api/call", {"name": name, "arguments": arguments})
    if result.get("isError"):
        raise RuntimeError(result["content"][0]["text"])
    return result["structuredContent"]


def settle(seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        state = api("/api/state")
        if state["capture"]["pending_count"] == 0:
            return state
        time.sleep(1)
    return api("/api/state")


class Eval:
    def __init__(self, out):
        self.out = Path(out).resolve()
        if self.out.exists():
            raise SystemExit("output directory must be new")
        self.data = self.out / "data"
        self.home = self.out / "fake-home"
        self.projects = self.out / "projects"
        for path in (self.data, self.home, self.projects):
            path.mkdir(parents=True)
        self.env = dict(os.environ, TASK_TRACE_DATA_DIR=str(self.data), TASK_TRACE_SCRIPTED_AS_INTERACTIVE="1",
                        TASK_TRACE_HOME=str(self.home))
        self.env.pop("TASK_TRACE_INTERNAL", None)
        self.log = open(self.out / "companion.log", "w")
        self.companion = subprocess.Popen([sys.executable, str(PLUGIN / "companion.py"), "--port", str(PORT),
                                           "--data-dir", str(self.data)], env=self.env, stdout=self.log, stderr=self.log,
                                          start_new_session=True)
        for _ in range(60):
            try:
                api("/api/health")
                break
            except Exception:
                time.sleep(0.5)
        self.sessions = {}
        self.records = []

    def close(self):
        os.killpg(self.companion.pid, signal.SIGTERM)
        self.companion.wait(timeout=30)

    def codex(self, scenario, project, prompt, env_extra=None):
        directory = self.projects / project
        directory.mkdir(exist_ok=True)
        env = dict(self.env, **(env_extra or {}))
        session = self.sessions.get(scenario)
        base = ["codex", "exec", "--skip-git-repo-check", "-c", 'sandbox_mode="workspace-write"']
        command = base + (["resume", session, prompt] if session else [prompt])
        started = time.time()
        completed = subprocess.run(command, cwd=directory, env=env, capture_output=True, text=True, timeout=900)
        output = completed.stdout + completed.stderr
        found = re.search(r"session id:\s*([0-9a-f-]{36})", output)
        if found and not session:
            self.sessions[scenario] = found.group(1)
        return output, time.time() - started

    def claude(self, scenario, project, prompt, env_extra=None):
        directory = self.projects / project
        directory.mkdir(exist_ok=True)
        settings = self.out / "claude-settings.json"
        if not settings.exists():
            preview = subprocess.run([sys.executable, str(ROOT / "scripts/configure-harness.py"), "--harness", "claude-code",
                                      "--config", str(settings)], capture_output=True, text=True, check=True)
            settings.write_text(json.dumps({"hooks": json.loads(preview.stdout)["hooks"]}))
        env = dict(self.env, **(env_extra or {}))
        for key in list(env):
            if key.startswith("CLAUDE_CODE_") or key in ("CLAUDECODE", "CLAUDE_PID"):
                env.pop(key)
        session = self.sessions.get(scenario)
        # Default permission mode: ordinary file edits and tests are allowed
        # explicitly; the checkpoint command relies on Task Trace's own hook.
        launcher = os.environ.get("TASK_TRACE_CLAUDE_BIN") or str(Path.home() / ".qlaude/qlaude")
        if not Path(launcher).exists():
            launcher = "claude"
        command = [launcher, "-p", prompt, "--settings", str(settings), "--output-format", "json",
                   "--permission-mode", "default", "--allowedTools",
                   "Read", "Edit", "Write", "Glob", "Grep", "Agent", "Task",
                   "Bash(python3 -m unittest:*)", "Bash(python3 -m pytest:*)", "Bash(ls:*)", "Bash(wc:*)"]
        if session:
            command += ["--resume", session]
        started = time.time()
        completed = subprocess.run(command, cwd=directory, env=env, capture_output=True, text=True, timeout=1200)
        try:
            result = json.loads(completed.stdout)
        except ValueError:
            result = {"result": completed.stdout + completed.stderr}
        if result.get("session_id"):
            self.sessions[scenario] = result["session_id"]
        output = "\ncodex\n" + str(result.get("result", "")) + "\n\n[permission_denials] " + json.dumps(result.get("permission_denials", []), ensure_ascii=False)
        return output, time.time() - started

    def snapshot(self, scenario, index, prompt, output, seconds, harness="codex", note=None):
        state = settle()
        session = self.sessions.get(scenario)
        task = None
        for item in state["tasks"]:
            if item.get("session_id") == session and item.get("harness") == harness:
                task = call("task_get", task_id=item["id"])["task"]
                task["display"] = {k: item.get(k) for k in ("title", "title_display_source", "hidden", "runtime_state", "jump", "cwd")}
        connection = sqlite3.connect(str(self.data / "task-trace.sqlite3"))
        connection.row_factory = sqlite3.Row
        checkpoints = [dict(row) for row in connection.execute(
            "SELECT via,outcome,errors_json,payload_json,created_at FROM trace_checkpoints WHERE session_id=? ORDER BY created_at", (session,))]
        connection.close()
        reply = output.strip().split("\ncodex\n")[-1][-3000:] if "\ncodex\n" in output else output[-3000:]
        record = {"scenario": scenario, "turn": index, "prompt": prompt, "note": note, "seconds": round(seconds),
                  "assistant_final": reply, "task": task, "checkpoints": checkpoints}
        path = self.out / scenario
        path.mkdir(exist_ok=True)
        (path / ("turn-%02d.json" % index)).write_text(json.dumps(record, ensure_ascii=False, indent=2))
        (path / ("turn-%02d.raw.txt" % index)).write_text(output)
        self.records.append(record)
        print("[%s#%d] %ss title=%s checkpoints=%s" % (scenario, index, round(seconds),
              task and task["display"]["title"], [c["outcome"] for c in checkpoints]), flush=True)
        return task

    def run_turns(self, scenario, project, turns, harness="codex"):
        for index, turn in enumerate(turns, 1):
            if callable(turn.get("before")):
                turn["before"](self, scenario)
            runner = self.claude if harness == "claude-code" else self.codex
            output, seconds = runner(scenario, project, turn["prompt"], turn.get("env"))
            self.snapshot(scenario, index, turn["prompt"], output, seconds, harness=harness, note=turn.get("note"))


def task_id(evaluation, scenario):
    for item in api("/api/state")["tasks"]:
        if item.get("session_id") == evaluation.sessions.get(scenario):
            return item["id"]
    raise RuntimeError("task not found")


def user_edits(evaluation, scenario):
    tid = task_id(evaluation, scenario)
    call("task_update", task_id=tid, title="我的待办 CLI")
    call("task_update", task_id=tid, notes="记得之后加 done 命令；发布前问一下许可证。")


def mark_all_read(evaluation, scenario):
    tid = task_id(evaluation, scenario)
    task = call("task_get", task_id=tid)["task"]
    sources = [s["id"] for n in task["nodes"] for s in n["sources"] if not s["read"]]
    if sources:
        call("task_mark_read", task_id=tid, source_ids=sources)


def rename_and_note(evaluation, scenario):
    tid = task_id(evaluation, scenario)
    call("task_update", task_id=tid, title="家庭记账")
    call("task_update", task_id=tid, notes="月底前要能导出给会计；别忘了多币种。")


def set_ai(enabled):
    def action(evaluation, scenario):
        api("/api/settings", {"ai": {"enabled": enabled}})
    return action


SCENARIOS = {
    # Proposal → adopted decision → superseded decision → reopen → blocked →
    # unblocked → manual rename + note → topic shift.
    "A": ("todo-cli", [
        {"prompt": "我想在这个目录做一个命令行待办工具 todo.py，支持 add 和 list。先别写代码：存储用 JSON 文件还是 SQLite，各有什么取舍？",
         "note": "proposal only"},
        {"prompt": "用 JSON 文件吧，简单。开始实现 add 和 list，并写一个 test_todo.py 用 unittest 测试，跑通。", "note": "adopt JSON + implement"},
        {"prompt": "我想到之后会有多个进程同时写，JSON 不合适了。改用 SQLite（标准库 sqlite3），把实现和测试都改过来并跑通。",
         "note": "supersede JSON with SQLite"},
        {"prompt": "list 输出里中文标题和英文标题对不齐，之前做的 list 需要修：按显示宽度对齐。修完跑测试。", "note": "reopen list",
         "before": None},
        {"prompt": "我想把它发布到 PyPI，但我还没有 PyPI 账号。先把 pyproject.toml 打包配置准备好，上传这一步等我有账号再说。",
         "note": "blocked on account", "before": user_edits},
        {"prompt": "PyPI 账号已经有了。不要真的上传，用 python3 -m build 能做的就做，做不了就检查 pyproject.toml 是否完整，把发布前检查完成。",
         "note": "unblocked"},
        {"prompt": "todo 先放一放。这个目录接下来改做一个番茄钟 pomodoro.py：默认 25 分钟倒计时，结束时打印提示，支持 --minutes 参数，写好测试。",
         "note": "topic shift; manual name must stay, suggestion expected"},
    ]),
    # Progress without AI summary stays visible → later catch-up; minor Q&A
    # gets folded after being read.
    "B": ("notes-app", [
        {"prompt": "在这个目录创建 notes.py：提供 add_note(text) 把笔记追加到 notes.txt，以及 list_notes() 读出全部笔记。",
         "note": "AI summary disabled for this turn", "before": set_ai(False)},
        {"prompt": "给 notes.py 加一个 search_notes(keyword)。", "note": "AI summary still disabled"},
        {"prompt": "写 test_notes.py 覆盖 add/list/search 并跑通。", "note": "AI re-enabled: must catch up the two earlier turns",
         "before": set_ai(True)},
        {"prompt": "notes.py 现在一共多少行？", "note": "minor Q&A"},
        {"prompt": "unittest 和 pytest 的主要区别是什么？一两句话就行。", "note": "minor Q&A"},
        {"prompt": "notes.txt 用什么编码写的？", "note": "minor Q&A", "before": mark_all_read},
        {"prompt": "给 notes.py 加 delete_note(index)，并补测试跑通。", "note": "real work after reading; old minor points may fold",
         "before": mark_all_read},
        {"prompt": "delete_note 的 index 是从 0 还是从 1 开始？", "note": "minor Q&A", "before": mark_all_read},
        {"prompt": "给 notes.py 加一个 count_notes()，补测试跑通。", "note": "work after more read minor Q&A: folding expected",
         "before": mark_all_read},
    ]),
    # Real Claude Code: proposal → decision → supersede → AI off/catch-up →
    # subagent → reopen → manual rename + note → shift.
    "D": ("budget-app", [
        {"prompt": "我想在这个目录做个记账脚本 budget.py：记录收支、按月汇总。金额用 float 还是 Decimal 存？先说说取舍，别写代码。",
         "note": "proposal only; first turn must still be named", "harness": "claude-code"},
        {"prompt": "用 float 就行，简单。实现 add(amount, category) 和 monthly_summary()，数据存 budget.json，再写 test_budget.py 用 unittest 跑通。",
         "note": "adopt float + implement"},
        {"prompt": "汇总出现了 0.30000000000000004 这种误差，改用 Decimal，实现和测试都改过来并跑通。", "note": "supersede float→Decimal; rework"},
        {"prompt": "顺手加一个 delete(index)，加测试。", "note": "AI summary disabled for this turn", "before": set_ai(False)},
        {"prompt": "用一个子代理（Agent 工具）独立审查 budget.py 有没有边界问题，把它的结论告诉我，先不要改代码。",
         "note": "AI re-enabled: catch up delete turn; subagent must not become a task", "before": set_ai(True)},
        {"prompt": "按子代理说的，把负数金额和空分类的校验补上，测试也补上并跑通。", "note": "fix after review", "before": rename_and_note},
        {"prompt": "记账先到这。这个目录接下来做一个汇率换算 fx.py：从本地 rates.json 读汇率，把金额换成人民币，写测试。",
         "note": "topic shift with manual name"},
    ]),
    # Codex again in the same project as D (multi-harness, same project), and
    # a recheck of first-turn naming / rework labelling with the revised brief.
    "E": ("budget-app", [
        {"prompt": "看一下这个目录里的 budget.py，汇总函数的输出格式能不能改成表格？先说方案，不改代码。", "note": "Codex, same project as D"},
        {"prompt": "按你说的表格方案改，跑测试。", "note": "implement"},
        {"prompt": "表格里中文分类名对不齐，修一下（这是刚才做完的功能），跑测试。", "note": "rework of finished item → issue"},
    ]),
    # Same turns as D, through Codex (used when the Claude Code CLI cannot log in).
    "F": None,
    # A second Codex session in the same project as A.
    "C": ("todo-cli", [
        {"prompt": "看一下 todo.py，告诉我目前支持哪些命令，不要修改文件。", "note": "second session, same project"},
    ]),
}


SCENARIOS["F"] = ("budget-codex", [dict(turn, harness="codex") for turn in SCENARIOS["D"][1]])
SCENARIOS["F"][1][4] = dict(SCENARIOS["F"][1][4], prompt="开一个子代理（spawn 一个 sub-agent）独立审查 budget.py 有没有边界问题，把它的结论告诉我，先不要改代码。")


def claude_hook_probe(evaluation):
    """Real Claude Code hooks fire before the model call; record what arrives."""
    settings = evaluation.out / "claude-settings.json"
    preview = subprocess.run([sys.executable, str(ROOT / "scripts/configure-harness.py"), "--harness", "claude-code",
                              "--config", str(settings)], capture_output=True, text=True, check=True)
    settings.write_text(json.dumps({"hooks": json.loads(preview.stdout)["hooks"]}))
    env = dict(evaluation.env)
    for key in list(env):
        if key.startswith("CLAUDE_CODE_") or key in ("CLAUDECODE", "CLAUDE_PID"):
            env.pop(key)
    directory = evaluation.projects / "todo-cli"
    completed = subprocess.run(["claude", "-p", "给 todo.py 补一个 README", "--settings", str(settings), "--output-format", "json"],
                               cwd=directory, env=env, capture_output=True, text=True, timeout=300)
    state = settle()
    probe = {"claude_output": completed.stdout[-1500:], "tasks": [
        {k: t.get(k) for k in ("title", "harness", "session_id", "cwd", "runtime_state", "hidden")} for t in state["tasks"]]}
    (evaluation.out / "claude-probe.json").write_text(json.dumps(probe, ensure_ascii=False, indent=2))
    print("[claude probe]", [t for t in probe["tasks"] if t["harness"] == "claude-code"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", default="A,B,C,probe")
    args = parser.parse_args()
    evaluation = Eval(args.out)
    try:
        for name in args.only.split(","):
            if name == "probe":
                claude_hook_probe(evaluation)
            elif name in SCENARIOS:
                project, turns = SCENARIOS[name]
                harness = turns[0].get("harness", "codex")
                evaluation.run_turns(name, project, turns, harness)
        state = settle()
        (evaluation.out / "final-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2))
    finally:
        evaluation.close()


if __name__ == "__main__":
    main()
