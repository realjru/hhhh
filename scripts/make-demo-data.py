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
        ("claude-code", "demo-hhhh", "hhhh", [
            (34560, "同时开好几个 AI 会话，切回来老是忘了它在干嘛。做个小窗口，每个会话一张卡片", "可以。卡片上放哪几项？我列了几种方案。",
             {"title": "开发 hhhh", "goal": "做一个浮窗，切回 AI 会话时几秒想起它在干什么", "status": "刚开始，正在设计任务卡的内容",
              "next": "确认卡片上放哪几项", "next_owner": "user", "stages": ["设计任务卡"]}),
            (34500, "卡片只放背景、现状、下一步，别的都不要", "好，按这三项来，开始接入 AI 工具。",
             {"goal": "做一个浮窗，切回 AI 会话时几秒想起它在干什么", "status": "卡片内容已确定，正在接入各家 AI 工具",
              "next": "接入主要的 AI 工具", "next_owner": "ai", "stages": ["设计任务卡", "接入各家 AI 工具"]}),
            (31680, "先接 Codex 和 Claude Code", "两个都接好了。", None),
            (28800, "窗口能贴在屏幕边上，鼠标碰到再滑出来", "已支持贴边隐藏。", None),
            (24480, "另起一个模型读聊天记录又慢又费钱，改成让会话里的 AI 自己写卡片", "同意。这样要重做更新流程：把卡片交给 AI，再校验它交回来的内容。",
             {"goal": "做一个浮窗，切回 AI 会话时几秒想起它在干什么", "status": "已接入主要工具，正在重做卡片的更新流程",
              "next": "让会话里的 AI 提交卡片更新", "next_owner": "ai",
              "stages": ["设计任务卡", "接入各家 AI 工具", {"pivot": "改由会话里的 AI 写卡片"}, "重做卡片更新流程"]}),
            (21600, "AI 写的内容要有校验，太长或写成流水账就退回", "已加校验，不合格会退回并说明原因。", None),
            (17280, "我手改过的内容锁住，AI 不许再动", "已支持锁定。", None),
            (10080, "加一条路径，能看出任务是怎么走到今天的", "路径加好了，阶段可以展开看当时的提问。",
             {"goal": "做一个浮窗，切回 AI 会话时几秒想起它在干什么", "status": "卡片更新和路径已完成，正在打磨界面和文档",
              "next": "打磨界面细节并补齐文档", "next_owner": "ai",
              "stages": ["设计任务卡", "接入各家 AI 工具", {"pivot": "改由会话里的 AI 写卡片"}, "重做卡片更新流程", "打磨界面和文档"]}),
            (2880, "转向的图标方向反了，路径是从上到下的", "已改为朝下。", None),
            (42, "README 和截图你看还缺什么？", "内容齐了。你确认一遍，没问题就可以发布。",
             {"goal": "做一个浮窗，切回 AI 会话时几秒想起它在干什么", "status": "卡片更新和路径已完成，正在打磨界面和文档",
              "next": "等你确认 README 和截图后发布", "next_owner": "user",
              "stages": ["设计任务卡", "接入各家 AI 工具", {"pivot": "改由会话里的 AI 写卡片"}, "重做卡片更新流程", "打磨界面和文档"]}),
        ]),
        ("codex", "demo-ppt", "q3-review", [
            (120, "帮我做一份给管理层的季度业务复盘 PPT，数据在这个文件夹里", "大纲列好了：业绩、亮点、问题、下季度计划。先做数据页。",
             {"title": "季度复盘 PPT", "goal": "做一份给管理层看的季度业务复盘 PPT", "status": "大纲已确定，正在做数据页",
              "next": "做完业绩和亮点的数据页", "next_owner": "ai", "stages": ["定大纲"]}),
            (50, "图表统一用公司模板的配色，每页只讲一个结论", "已按模板重排，数据页完成，正在写结论页。",
             {"goal": "做一份给管理层看的季度业务复盘 PPT", "status": "大纲和数据页已完成，正在做结论页",
              "next": "补上问题和下季度计划的结论页", "next_owner": "ai", "stages": ["定大纲", "制作页面"]}),
        ]),
        ("gemini-cli", "demo-article", "launch-post", [
            (14, "帮我写一篇新产品的发布文章，面向普通用户，一千字左右", "初稿写好了。标题给了三个，你选一个。",
             {"title": "写产品发布文章", "goal": "写一篇面向普通用户的新产品发布文章", "status": "初稿已完成，标题有三个待选",
              "next": "等你选定标题", "next_owner": "user", "stages": ["写初稿"]}),
        ]),
        ("qwen-code", "demo-setup", "new-laptop", [
            (6, "新电脑到了，帮我把开发环境装好：Git、Node、Python 和常用的命令行工具", None,
             {"title": "配置新电脑开发环境", "goal": "在新电脑上装好常用的开发环境", "status": "基础工具已装好，正在安装语言运行环境",
              "next": "装完后逐个验证能用", "next_owner": "ai", "stages": ["安装"]}),
        ]),
    ],
    "en": [
        ("claude-code", "demo-hhhh", "hhhh", [
            (34560, "I run several AI sessions at once and forget what each was doing when I switch back. Build a small window with one card per session",
             "Sure. What goes on a card? Here are a few options.",
             {"title": "Building hhhh", "goal": "A floating window that recalls each AI session in seconds", "status": "Just started; deciding what goes on a task card",
              "next": "Agree on what a card shows", "next_owner": "user", "stages": ["Design the task card"]}),
            (34500, "Only goal, status and next step on the card, nothing else", "OK, those three. Connecting the AI tools next.",
             {"goal": "A floating window that recalls each AI session in seconds", "status": "The card is settled; connecting the AI tools",
              "next": "Connect the main AI tools", "next_owner": "ai", "stages": ["Design the task card", "Connect AI tools"]}),
            (31680, "Start with Codex and Claude Code", "Both are connected.", None),
            (28800, "Let the window dock to a screen edge and slide out when the pointer touches it", "Edge docking works.", None),
            (24480, "A second model re-reading the chats is slow and costly. Have the AI in the session write the card itself",
             "Agreed. The update flow has to be rebuilt: hand the AI the card, then check what it sends back.",
             {"goal": "A floating window that recalls each AI session in seconds", "status": "The main tools are connected; rebuilding card updates",
              "next": "Have the session AI submit card updates", "next_owner": "ai",
              "stages": ["Design the task card", "Connect AI tools", {"pivot": "Session AI writes cards"}, "Rebuild card updates"]}),
            (21600, "Check what the AI writes: send it back if it is too long or reads like a log", "Checks added; a rejected update comes back with the reason.", None),
            (17280, "Lock whatever I edit by hand so the AI leaves it alone", "Locking works.", None),
            (10080, "Add a path that shows how the task got to where it is", "The path is in; a stage opens to the prompts of that period.",
             {"goal": "A floating window that recalls each AI session in seconds", "status": "Card updates and the path work; polishing now",
              "next": "Polish the UI and finish the docs", "next_owner": "ai",
              "stages": ["Design the task card", "Connect AI tools", {"pivot": "Session AI writes cards"}, "Rebuild card updates", "Polish UI and docs"]}),
            (2880, "The pivot icon points the wrong way; the path runs top to bottom", "It opens downwards now.", None),
            (42, "Is anything still missing from the README and screenshots?", "It is all there. Look it over; if it is fine, we can release.",
             {"goal": "A floating window that recalls each AI session in seconds", "status": "Card updates and the path work; polishing now",
              "next": "Your call: review the README, then release", "next_owner": "user",
              "stages": ["Design the task card", "Connect AI tools", {"pivot": "Session AI writes cards"}, "Rebuild card updates", "Polish UI and docs"]}),
        ]),
        ("codex", "demo-ppt", "q3-review", [
            (120, "Make a quarterly business review deck for management; the data is in this folder", "Outline: results, highlights, problems, next quarter. Starting with the data slides.",
             {"title": "Quarterly review deck", "goal": "A quarterly business review deck for management", "status": "The outline is set; building the data slides",
              "next": "Finish the results and highlights slides", "next_owner": "ai", "stages": ["Outline"]}),
            (50, "Use the company template colors for charts, and one conclusion per slide", "Relaid on the template. Data slides are done; writing the conclusions.",
             {"goal": "A quarterly business review deck for management", "status": "Outline and data slides are done; writing conclusions",
              "next": "Add the problems and next-quarter slides", "next_owner": "ai", "stages": ["Outline", "Build slides"]}),
        ]),
        ("gemini-cli", "demo-article", "launch-post", [
            (14, "Write a launch post for our new product, for general readers, about 600 words", "The draft is done. There are three titles; pick one.",
             {"title": "Product launch post", "goal": "A launch post for the new product, for general readers", "status": "The draft is done; three titles to choose from",
              "next": "Your call: pick the title", "next_owner": "user", "stages": ["Write the draft"]}),
        ]),
        ("qwen-code", "demo-setup", "new-laptop", [
            (6, "My new laptop arrived. Set up the dev environment: Git, Node, Python and the usual command-line tools", None,
             {"title": "Set up the new laptop", "goal": "A working dev environment on the new laptop", "status": "Basic tools are installed; installing language runtimes",
              "next": "Verify each tool once installed", "next_owner": "ai", "stages": ["Install"]}),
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

    # Two pinned tasks: a long one with a path, and a short one that has none yet.
    for session in ("demo-hhhh", "demo-ppt"):
        store.task_pin(task_of(session), True)
    send("qwen-code", "demo-setup", "new-laptop", "PermissionRequest", 5, prompt_id="demo-setup-p1",
         tool_name="Bash", tool_input={"command": "brew install node python"})
    # Codex sessions without a session file count as host-internal and are hidden; this is a real task.
    store.task_set_visibility(task_of("demo-ppt"), "shown")
    # Earlier work has been read; the launch post has a new reply waiting.
    for session in ("demo-hhhh", "demo-ppt", "demo-setup"):
        task_id = task_of(session)
        sources = [s["id"] for n in store.task_get(task_id)["task"]["nodes"] for s in n["sources"]]
        store.task_mark_read(task_id, sources)
    (data / "demo-update.json").unlink(missing_ok=True)
    print("Demo data:", data)


if __name__ == "__main__":
    main()
