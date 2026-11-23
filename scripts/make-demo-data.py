#!/usr/bin/env python3
"""Build a data folder of made-up tasks for screenshots, through the real event and update pipeline.

    python3 scripts/make-demo-data.py <empty folder> [--lang zh|en]

Run the app on it with an empty home folder, so nothing from this Mac's own sessions is imported:

    HOME=<empty folder> TASK_TRACE_DATA_DIR=<data folder> "hhhh.app/Contents/MacOS/TaskTraceDesktop" -tasktrace.onboarded YES
"""
import argparse
import contextlib
import datetime
import io
import json
from pathlib import Path
import sys

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "task-trace"
sys.path.insert(0, str(PLUGIN))

# Each session: (tool, session, project folder, [(minutes ago, prompt, reply or None, card update or None)]).
# Card updates follow the recall-card rules: the whole card, at the level of the whole task.
TEXT = {
    "zh": [
        ("claude-code", "demo-weather", "weather-app", [
            (30240, "做一个离线天气 App：没网的时候也能看最近的预报", "先比较了两种缓存方案，你倾向哪个？",
             {"title": "离线天气 App", "goal": "做一个离线也能查看天气的 App", "status": "刚开始，正在比较缓存方案",
              "next": "选定缓存方案", "next_owner": "user", "stages": ["设计方案"]}),
            (30200, "先用 SQLite 吧", "已改为 SQLite 缓存，测试通过。",
             {"goal": "做一个离线也能查看天气的 App", "status": "离线缓存已能用，正在做后台刷新",
              "next": "接入后台刷新", "next_owner": "ai", "stages": ["设计方案", "开发离线功能"]}),
            (28800, "界面上统一用词、单位跟随系统", "改好了。", None),
            (27300, "后台刷新太费电，改成打开 App 时再刷新", "已改为打开时刷新。", None),
            (20160, "自己维护天气接口太累了，改用系统自带的天气服务", "可以。这样不用自建后端，但要重写数据层。我开始改。",
             {"goal": "做一个离线也能查看天气的 App", "status": "正在把数据来源换成系统天气服务",
              "next": "重写数据层", "next_owner": "ai",
              "stages": ["设计方案", "开发离线功能", {"pivot": "改用系统天气服务"}, "接入系统天气服务"]}),
            (20000, "旧的接口代码删掉", "已删除，测试通过。", None),
            (10080, "数据超过 6 小时就提醒用户可能过期", "加好了，离线测试通过。",
             {"goal": "做一个离线也能查看天气的 App", "status": "主体功能已完成，正在打磨界面和测试",
              "next": "根据测试结果打磨细节", "next_owner": "ai",
              "stages": ["设计方案", "开发离线功能", {"pivot": "改用系统天气服务"}, "接入系统天气服务", "打磨界面和测试"]}),
            (1500, "深色模式下图标看不清", "换了一套深色图标。", None),
            (180, "把全部测试再跑一遍", "全部通过。", None),
            (42, "下一步先做小组件还是推送？", "两个都可以：小组件更直观，推送要先申请权限。你来定。",
             {"goal": "做一个离线也能查看天气的 App", "status": "主体功能已完成，正在打磨界面和测试",
              "next": "等你决定先做小组件还是推送", "next_owner": "user",
              "stages": ["设计方案", "开发离线功能", {"pivot": "改用系统天气服务"}, "接入系统天气服务", "打磨界面和测试"]}),
        ]),
        ("codex", "demo-blog", "blog", [
            (30, "把博客从 Hexo 迁到 Astro", "迁移脚本写好了，正在转换文章…",
             {"title": "博客迁移", "goal": "把博客迁到 Astro，旧链接不失效", "status": "迁移脚本已完成，正在转换文章",
              "next": "检查旧链接跳转", "next_owner": "ai", "stages": ["迁移文章"]}),
            (2, "继续，顺便把旧链接做重定向", None, None),
        ]),
        ("claude-code", "demo-login", "api-server", [
            (12, "登录 30 秒就超时，查一下", "原因是令牌刷新用错了时钟，已修复并加了测试。",
             {"title": "修复登录超时", "goal": "让登录状态按设定的时间保持", "status": "已找到原因并修复，测试通过",
              "next": "在测试环境验证", "next_owner": "user", "stages": ["排查", "修复"]}),
        ]),
        ("gemini-cli", "demo-docs", "api-docs", [
            (95, "把 API 文档按模块整理一下", "已按模块整理完成，并补了示例。",
             {"title": "整理 API 文档", "goal": "让 API 文档按模块组织、每个接口有示例", "status": "主要模块已整理完成",
              "next": "补错误码说明", "next_owner": "ai", "stages": ["整理文档"]}),
        ]),
        ("qwen-code", "demo-csv", "reports", [
            (6, "导出功能加上 CSV 格式", None,
             {"title": "报表导出 CSV", "goal": "让报表可以导出为 CSV", "status": "导出已实现，正在运行测试",
              "next": "测试通过后交付", "next_owner": "ai", "stages": ["开发导出"]}),
        ]),
        ("codex", "demo-react", "web", [
            (2900, "依赖升级到 React 19", "已升级并修复废弃接口，全部测试通过。",
             {"title": "升级 React 19", "goal": "把项目升级到 React 19，功能不变", "status": "升级已完成，测试全部通过",
              "next": "上线后观察一周", "next_owner": "ai", "stages": ["升级依赖"]}),
        ]),
    ],
    "en": [
        ("claude-code", "demo-weather", "weather-app", [
            (30240, "Build an offline weather app: show the latest forecast without a network", "Compared two caches. Which do you prefer?",
             {"title": "Offline weather app", "goal": "An app that shows the weather even offline", "status": "Just started; comparing cache options",
              "next": "Pick the cache", "next_owner": "user", "stages": ["Design"]}),
            (30200, "Go with SQLite", "Switched to an SQLite cache; tests pass.",
             {"goal": "An app that shows the weather even offline", "status": "The offline cache works; adding background refresh",
              "next": "Add background refresh", "next_owner": "ai", "stages": ["Design", "Build offline mode"]}),
            (28800, "Unify the wording and follow the system units", "Done.", None),
            (27300, "Background refresh drains the battery; refresh when the app opens instead", "Now refreshes on open.", None),
            (20160, "Running our own weather API is too much work; use the system weather service", "Sure. No backend to run, but the data layer needs a rewrite. Starting now.",
             {"goal": "An app that shows the weather even offline", "status": "Moving the data source to the system weather service",
              "next": "Rewrite the data layer", "next_owner": "ai",
              "stages": ["Design", "Build offline mode", {"pivot": "Switch to system weather"}, "Connect system weather"]}),
            (20000, "Delete the old API code", "Deleted; tests pass.", None),
            (10080, "Warn when data is older than 6 hours", "Added; offline tests pass.",
             {"goal": "An app that shows the weather even offline", "status": "The main features are done; polishing and testing",
              "next": "Polish details after testing", "next_owner": "ai",
              "stages": ["Design", "Build offline mode", {"pivot": "Switch to system weather"}, "Connect system weather", "Polish and test"]}),
            (1500, "The icons are hard to see in dark mode", "Switched to a dark icon set.", None),
            (180, "Run the whole test suite again", "All passing.", None),
            (42, "Widget or push notifications next?", "Either works: a widget is more visible, push needs permission first. Your call.",
             {"goal": "An app that shows the weather even offline", "status": "The main features are done; polishing and testing",
              "next": "Your call: widget or push notifications first", "next_owner": "user",
              "stages": ["Design", "Build offline mode", {"pivot": "Switch to system weather"}, "Connect system weather", "Polish and test"]}),
        ]),
        ("codex", "demo-blog", "blog", [
            (30, "Move the blog from Hexo to Astro", "The migration script is ready; converting posts…",
             {"title": "Blog migration", "goal": "Move the blog to Astro without breaking old links", "status": "The script is done; converting posts",
              "next": "Check redirects for old links", "next_owner": "ai", "stages": ["Move posts"]}),
            (2, "Go on, and redirect the old links", None, None),
        ]),
        ("claude-code", "demo-login", "api-server", [
            (12, "Login times out after 30 seconds, please look", "Found the cause and fixed it, with a test.",
             {"title": "Login timeout fix", "goal": "Keep users signed in for the configured time", "status": "Cause found and fixed; tests pass",
              "next": "Verify on staging", "next_owner": "user", "stages": ["Investigate", "Fix"]}),
        ]),
        ("gemini-cli", "demo-docs", "api-docs", [
            (95, "Organize the API docs by module", "Grouped by module, with examples.",
             {"title": "API docs cleanup", "goal": "API docs grouped by module, each endpoint with an example", "status": "The main modules are done",
              "next": "Document error codes", "next_owner": "ai", "stages": ["Reorganize docs"]}),
        ]),
        ("qwen-code", "demo-csv", "reports", [
            (6, "Add CSV to the report export", None,
             {"title": "Report CSV export", "goal": "Reports can be exported as CSV", "status": "Export is written; running tests",
              "next": "Hand over once tests pass", "next_owner": "ai", "stages": ["Build export"]}),
        ]),
        ("codex", "demo-react", "web", [
            (2900, "Upgrade to React 19", "Upgraded and fixed deprecated APIs; all tests pass.",
             {"title": "React 19 upgrade", "goal": "Upgrade to React 19 with no behavior change", "status": "Upgrade done; all tests pass",
              "next": "Watch it for a week after release", "next_owner": "ai", "stages": ["Upgrade"]}),
        ]),
    ],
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

    from events import EventStore
    from settings import update_settings
    import checkpoint
    import trace_checkpoint

    update_settings({"ai": {"language": options.lang, "scope": "all", "enabled": True}}, data)
    events = EventStore(data)
    store = events.store
    now = datetime.datetime.now(datetime.timezone.utc)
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

    def update(harness, session, delta, minutes_ago):
        # Stages start when the turn happened, not when this script runs.
        stamp = (now - datetime.timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")
        checkpoint._now = lambda: stamp
        inbox = data / "demo-update.json"
        inbox.write_text(json.dumps(delta, ensure_ascii=False), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = trace_checkpoint.main(["--harness", harness, "--session", session, "--data-dir", str(data), "--file", str(inbox)])
        if code != 0 or "updated" not in output.getvalue():
            sys.exit("Update rejected for %s: %s" % (session, output.getvalue()))

    for harness, session, project, turns in TEXT[options.lang]:
        for number, (minutes_ago, prompt, reply, delta) in enumerate(turns, 1):
            prompt_id = "%s-p%d" % (session, number)
            send(harness, session, project, "UserPromptSubmit", minutes_ago, prompt=prompt, prompt_id=prompt_id)
            if delta:
                update(harness, session, delta, minutes_ago)
            if reply is not None:
                send(harness, session, project, "Stop", minutes_ago - 1, prompt_id=prompt_id, last_assistant_message=reply)

    store.task_pin(task_of("demo-weather"), True)
    send("qwen-code", "demo-csv", "reports", "PermissionRequest", 5, prompt_id="demo-csv-p1",
         tool_name="Bash", tool_input={"command": "npm test -- export"})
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
