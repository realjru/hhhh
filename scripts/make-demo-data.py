#!/usr/bin/env python3
"""Build a data folder of made-up tasks for screenshots, through the real event and update pipeline.

    python3 scripts/make-demo-data.py <empty folder> [--lang zh|en]

Run the app on it with an empty home folder, so nothing from this Mac's own sessions is imported:

    HOME=<empty folder> TASK_TRACE_DATA_DIR=<data folder> "Task Trace.app/Contents/MacOS/Task Trace" -tasktrace.onboarded YES
"""
import argparse
import datetime
import json
from pathlib import Path
import sys

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "task-trace"
sys.path.insert(0, str(PLUGIN))

TEXT = {
    "zh": {
        "weather": [
            ("做一个离线天气 App：没网的时候也能看最近的预报", "比较了两种缓存：JSON 文件简单，SQLite 适合并发写入。你倾向哪个？",
             {"title": "离线天气缓存", "goal": "没网时也能看到最近的天气预报；数据只存在设备上",
              "status": "比较了 JSON 文件和 SQLite 两种缓存方案", "next": "选定缓存方案", "next_owner": "user",
              "trace": [{"turn": "current", "text": "比较 JSON 与 SQLite 缓存方案", "kind": "progress"}]}),
            ("先用 JSON 文件吧", "已改为 JSON 文件缓存，12 个测试通过。",
             {"status": "JSON 缓存可用，12 个测试通过", "next": "接入后台刷新", "next_owner": "ai",
              "decisions": [{"id": "new:json", "text": "缓存用 JSON 文件", "basis": "user"}],
              "trace": [{"turn": "current", "text": "JSON 缓存写好，12 个测试通过", "kind": "progress"}]}),
            ("后台刷新会和前台同时写，改用 SQLite", "已切换到 SQLite 并开启 WAL，并发写入测试通过。",
             {"status": "缓存改用 SQLite，并发写入测试通过", "next": "统一界面用词",
              "decisions": [{"id": "new:sqlite", "text": "缓存改用 SQLite", "why": "后台与前台同时写入", "basis": "user",
                             "supersedes": ["@json"]}],
              "trace": [{"turn": "current", "text": "缓存从 JSON 改为 SQLite，并发测试通过", "kind": "pivot", "weight": "key"}]}),
            ("界面上「预报」都叫「天气」；温度单位跟随系统；时间一律显示本地时间", "三处都改好了。",
             {"decisions": [{"id": "new:word", "text": "界面上「预报」统一叫「天气」", "basis": "user"},
                            {"id": "new:unit", "text": "温度单位跟随系统设置", "basis": "user"},
                            {"id": "new:time", "text": "时间一律显示本地时间", "basis": "user"},
                            {"id": "new:airplane", "kind": "practice", "text": "每次改缓存都在飞行模式下测一遍", "basis": "user"}],
              "trace": [{"turn": "current", "text": "统一界面用词与单位", "kind": "progress", "weight": "minor"}]}),
            ("把用词相关的决定整理一下", "已合并为一条。",
             {"decisions": [{"id": "new:wording", "text": "界面用词：天气、本地时间，温度单位跟随系统", "basis": "user",
                             "merges": ["@word", "@unit", "@time"]}],
              "trace": [{"turn": "@step4", "turns": ["current"], "text": "统一界面用词与单位"}],
              "phases": [{"id": "new:cache", "title": "缓存方案：比较后定为 SQLite", "steps": ["@step1", "@step2", "@step3"], "state": "done"}]}),
            ("数据超过 6 小时就提醒用户可能过期", "加好了过期提示；顺手修了时区导致的误判，离线测试通过。",
             {"status": "离线缓存与过期提示已完成，离线测试通过", "next": "选下一个功能",
              "decisions": [{"id": "new:stale", "text": "数据超过 6 小时提示可能过期", "basis": "implemented"},
                            {"id": "new:swifttest", "kind": "practice", "text": "提交前运行 swift test", "basis": "user"}],
              "trace": [{"turn": "current", "text": "过期提示上线，离线测试通过", "kind": "milestone", "weight": "key"},
                        {"turn": "current", "text": "修复时区导致的过期误判", "kind": "issue", "weight": "minor"}]}),
            ("下一步先做小组件还是推送？", "两个都可以：小组件更直观，推送要先申请权限。你来定。",
             {"next": "等你决定先做小组件还是推送通知", "next_owner": "user"}),
        ],
        "blog": ("把博客从 Hexo 迁到 Astro", "迁移脚本写好了，正在转换 120 篇文章…",
                 {"title": "博客迁移到 Astro", "goal": "博客迁到 Astro，旧链接不失效", "status": "迁移脚本完成，正在转换文章",
                  "next": "检查旧链接重定向", "trace": [{"turn": "current", "text": "写好 Hexo 到 Astro 的迁移脚本", "kind": "progress"}]},
                 "继续，顺便把旧链接做重定向"),
        "login": ("登录 30 秒就超时，查一下", "原因是会话令牌刷新时用错了时钟，已修复并加了测试。",
                  {"title": "修复登录超时", "goal": "登录状态按设定的 7 天保持", "status": "令牌刷新的时钟问题已修复，测试通过",
                   "next": "在测试环境验证", "trace": [{"turn": "current", "text": "定位并修复令牌刷新的时钟问题", "kind": "issue"}]}),
        "docs": ("把 API 文档按模块整理一下", "已按用户、订单、支付三个模块整理，补了 8 个示例。",
                 {"title": "整理 API 文档", "goal": "API 文档按模块组织，每个接口有示例", "status": "三个模块整理完成，补了 8 个示例",
                  "next": "补错误码说明", "trace": [{"turn": "current", "text": "按模块重排文档并补示例", "kind": "milestone"}]}),
        "csv": ("导出功能加上 CSV 格式", None,
                {"title": "报表导出 CSV", "goal": "报表可以导出为 CSV", "status": "导出代码写好，准备运行测试", "next": "运行导出测试",
                 "trace": [{"turn": "current", "text": "实现 CSV 导出", "kind": "progress"}]}),
        "react": ("依赖升级到 React 19", "已升级并修复 3 处废弃 API，全部测试通过。",
                  {"title": "升级到 React 19", "goal": "依赖升级到 React 19，功能不变", "status": "升级完成，全部测试通过", "next": "",
                   "trace": [{"turn": "current", "text": "升级到 React 19，修复 3 处废弃 API", "kind": "milestone"}]}),
    },
    "en": {
        "weather": [
            ("Build an offline weather app: show the latest forecast without a network", "Compared two caches: JSON files are simple, SQLite handles concurrent writes. Which do you prefer?",
             {"title": "Offline weather cache", "goal": "Show the latest forecast offline; data stays on the device",
              "status": "Compared JSON files and SQLite for the cache", "next": "Pick the cache", "next_owner": "user",
              "trace": [{"turn": "current", "text": "Compared JSON and SQLite caches", "kind": "progress"}]}),
            ("Go with JSON files for now", "Switched to a JSON file cache; 12 tests pass.",
             {"status": "JSON cache works; 12 tests pass", "next": "Add background refresh", "next_owner": "ai",
              "decisions": [{"id": "new:json", "text": "Cache in JSON files", "basis": "user"}],
              "trace": [{"turn": "current", "text": "JSON cache done; 12 tests pass", "kind": "progress"}]}),
            ("Background refresh writes while the app does; switch to SQLite", "Moved to SQLite with WAL; concurrent write tests pass.",
             {"status": "Cache moved to SQLite; concurrent write tests pass", "next": "Unify UI wording",
              "decisions": [{"id": "new:sqlite", "text": "Cache in SQLite", "why": "concurrent writes", "basis": "user",
                             "supersedes": ["@json"]}],
              "trace": [{"turn": "current", "text": "Cache moved from JSON to SQLite; concurrency tested", "kind": "pivot", "weight": "key"}]}),
            ("Call it 'weather' not 'forecast'; temperature unit follows the system; always show local time", "All three are done.",
             {"decisions": [{"id": "new:word", "text": "Say 'weather', not 'forecast', in the UI", "basis": "user"},
                            {"id": "new:unit", "text": "Temperature unit follows the system", "basis": "user"},
                            {"id": "new:time", "text": "Always show local time", "basis": "user"},
                            {"id": "new:airplane", "kind": "practice", "text": "Test every cache change in airplane mode", "basis": "user"}],
              "trace": [{"turn": "current", "text": "Unified UI wording and units", "kind": "progress", "weight": "minor"}]}),
            ("Tidy up the wording decisions", "Merged them into one.",
             {"decisions": [{"id": "new:wording", "text": "UI wording: weather, local time, system temperature unit", "basis": "user",
                             "merges": ["@word", "@unit", "@time"]}],
              "trace": [{"turn": "@step4", "turns": ["current"], "text": "Unified UI wording and units"}],
              "phases": [{"id": "new:cache", "title": "Cache: compared options, chose SQLite", "steps": ["@step1", "@step2", "@step3"], "state": "done"}]}),
            ("Warn when data is older than 6 hours", "Added the stale-data warning and fixed a time zone bug; offline tests pass.",
             {"status": "Offline cache and stale warning done; offline tests pass", "next": "Pick the next feature",
              "decisions": [{"id": "new:stale", "text": "Warn when data is older than 6 hours", "basis": "implemented"},
                            {"id": "new:swifttest", "kind": "practice", "text": "Run swift test before committing", "basis": "user"}],
              "trace": [{"turn": "current", "text": "Stale-data warning shipped; offline tests pass", "kind": "milestone", "weight": "key"},
                        {"turn": "current", "text": "Fixed a time zone bug in the stale check", "kind": "issue", "weight": "minor"}]}),
            ("Widget or push notifications next?", "Either works: a widget is more visible, push needs permission first. Your call.",
             {"next": "Your call: widget or push notifications first", "next_owner": "user"}),
        ],
        "blog": ("Move the blog from Hexo to Astro", "The migration script is ready; converting 120 posts…",
                 {"title": "Blog to Astro", "goal": "Move the blog to Astro without breaking old links", "status": "Migration script done; converting posts",
                  "next": "Check redirects for old links", "trace": [{"turn": "current", "text": "Wrote the Hexo to Astro migration script", "kind": "progress"}]},
                 "Go on, and redirect the old links"),
        "login": ("Login times out after 30 seconds, please look", "Token refresh used the wrong clock; fixed with a test.",
                  {"title": "Login timeout fix", "goal": "Keep users signed in for the configured 7 days", "status": "Token refresh clock fixed; tests pass",
                   "next": "Verify on staging", "trace": [{"turn": "current", "text": "Found and fixed the token refresh clock", "kind": "issue"}]}),
        "docs": ("Organize the API docs by module", "Grouped into users, orders and payments, with 8 new examples.",
                 {"title": "API docs cleanup", "goal": "API docs grouped by module, every endpoint with an example", "status": "Three modules done; 8 examples added",
                  "next": "Document error codes", "trace": [{"turn": "current", "text": "Regrouped docs by module, added examples", "kind": "milestone"}]}),
        "csv": ("Add CSV to the report export", None,
                {"title": "Report CSV export", "goal": "Reports can be exported as CSV", "status": "Export code written; about to run tests", "next": "Run the export tests",
                 "trace": [{"turn": "current", "text": "Implemented CSV export", "kind": "progress"}]}),
        "react": ("Upgrade to React 19", "Upgraded and fixed 3 deprecated APIs; all tests pass.",
                  {"title": "React 19 upgrade", "goal": "Upgrade to React 19 with no behavior change", "status": "Upgrade done; all tests pass", "next": "",
                   "trace": [{"turn": "current", "text": "Upgraded to React 19, fixed 3 deprecated APIs", "kind": "milestone"}]}),
    },
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder")
    parser.add_argument("--lang", choices=("zh", "en"), default="zh")
    options = parser.parse_args()
    data = Path(options.folder).expanduser().resolve()
    if data.exists() and any(data.iterdir()):
        sys.exit("Use an empty folder: %s" % data)
    data.mkdir(parents=True, exist_ok=True)

    from checkpoint import alias
    from events import EventStore
    from settings import update_settings
    import trace_checkpoint

    update_settings({"ai": {"language": options.lang, "scope": "all", "enabled": True}}, data)
    events = EventStore(data)
    store = events.store
    now = datetime.datetime.now(datetime.timezone.utc)
    text = TEXT[options.lang]
    home = "/Users/demo/Projects/"

    def send(harness, session, project, name, minutes_ago, **fields):
        payload = {"hook_event_name": name, "session_id": session, "cwd": home + project,
                   "timestamp": (now - datetime.timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")}
        payload.update(fields)
        events.enqueue(payload, harness=harness, format="claude-code")
        result = events.process_pending()
        assert result["failed"] == 0, result

    def task_of(session):
        with store._transaction() as db:
            return db.execute("SELECT task_id FROM capture_threads WHERE session_id=?", (session,)).fetchone()[0]

    def update(harness, session, delta, refs):
        resolved = json.loads(json.dumps(delta), object_hook=None)

        def swap(value):
            if isinstance(value, str) and value.startswith("@"):
                return refs[value[1:]]
            if isinstance(value, list):
                return [swap(v) for v in value]
            if isinstance(value, dict):
                return {k: swap(v) for k, v in value.items()}
            return value
        inbox = data / "demo-update.json"
        inbox.write_text(json.dumps(swap(resolved), ensure_ascii=False), encoding="utf-8")
        import contextlib, io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = trace_checkpoint.main(["--harness", harness, "--session", session, "--data-dir", str(data), "--file", str(inbox)])
        if code != 0 or "updated" not in output.getvalue():
            sys.exit("Update rejected for %s: %s" % (session, output.getvalue()))

    def turn(harness, session, project, number, minutes_ago, prompt, reply, delta, refs):
        prompt_id = "%s-p%d" % (session, number)
        send(harness, session, project, "UserPromptSubmit", minutes_ago, prompt=prompt, prompt_id=prompt_id)
        if delta:
            update(harness, session, delta, refs)
        if reply is not None:
            send(harness, session, project, "Stop", minutes_ago - 1, prompt_id=prompt_id, last_assistant_message=reply)

    # The pinned task: a week of work, ending with a question for the user.
    refs = {}
    times = [2900, 2850, 2700, 1500, 1460, 180, 42]
    for number, (prompt, reply, delta) in enumerate(text["weather"], 1):
        turn("claude-code", "demo-weather", "weather-app", number, times[number - 1], prompt, reply, delta, refs)
        task = store.task_get(task_of("demo-weather"))["task"]
        for decision in task["decisions"]:
            key = {"缓存用 JSON 文件": "json", "Cache in JSON files": "json"}.get(decision["statement"])
            for marker in ("word", "unit", "time"):
                if decision["statement"] == next(d["text"] for d in text["weather"][3][2]["decisions"] if d["id"] == "new:" + marker):
                    key = marker
            if key:
                refs[key] = alias(decision["id"])
        steps = [n for n in task["nodes"] if n["summarized_at"]]
        for index, node in enumerate(steps[:4], 1):
            refs.setdefault("step%d" % index, alias(node["id"]))
    weather = task_of("demo-weather")
    store.task_pin(weather, True)

    # Other sessions, one per status.
    prompt, reply, delta, follow = text["blog"]
    turn("codex", "demo-blog", "blog", 1, 30, prompt, reply, delta, {})
    send("codex", "demo-blog", "blog", "UserPromptSubmit", 2, prompt=follow, prompt_id="demo-blog-p2")

    prompt, reply, delta = text["login"]
    turn("claude-code", "demo-login", "api-server", 1, 12, prompt, reply, delta, {})

    prompt, reply, delta = text["docs"]
    turn("gemini-cli", "demo-docs", "api-docs", 1, 95, prompt, reply, delta, {})

    prompt, reply, delta = text["csv"]
    turn("qwen-code", "demo-csv", "reports", 1, 6, prompt, reply, delta, {})
    send("qwen-code", "demo-csv", "reports", "PermissionRequest", 5, prompt_id="demo-csv-p1",
         tool_name="Bash", tool_input={"command": "npm test -- export"})

    prompt, reply, delta = text["react"]
    turn("codex", "demo-react", "web", 1, 2900, prompt, reply, delta, {})

    # Codex sessions without a session file count as host-internal and are hidden; these are real tasks.
    for session in ("demo-blog", "demo-react"):
        store.task_set_visibility(task_of(session), "shown")
    # Earlier work has been read; the login fix has a new reply waiting.
    for session in ("demo-weather", "demo-blog", "demo-docs", "demo-csv", "demo-react"):
        task_id = task_of(session)
        sources = [s["id"] for n in store.task_get(task_id)["task"]["nodes"] for s in n["sources"]]
        store.task_mark_read(task_id, sources)
    (data / "demo-update.json").unlink(missing_ok=True)
    print("Demo data:", data)


if __name__ == "__main__":
    main()
