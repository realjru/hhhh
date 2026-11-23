import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
from companion import Companion
from events import EventStore, FIELD_LIMIT, compact_payload
from settings import update_settings
from heuristics import auto_title, brief, clean_prompt, is_automated, node_summary


SUGGESTION = ("This is an app-generated request for a suggested next user message. "
              "The user did not write this message.\n\nPredict the single message…")
OVERVIEW = "# Overview\n\nGenerate 0 to 3 hyperpersonalized suggestions for what this user can do with Codex"
AMBIENT = ("<in-app-browser-context source=\"ambient-ui-state\">\n# In app browser:\n- Current URL: http://x\n"
           "</in-app-browser-context>\n\n## My request:\n/goal 把游戏改造为技能版国际象棋，直接实施并实测。")


class HeuristicTests(unittest.TestCase):
    def test_host_automation_is_recognized_but_user_prose_is_not(self):
        self.assertTrue(is_automated(SUGGESTION))
        self.assertTrue(is_automated(OVERVIEW))
        self.assertFalse(is_automated("帮我写一个关于 app-generated request 的说明"))

    def test_ambient_blocks_and_slash_commands_are_removed(self):
        self.assertEqual(clean_prompt(AMBIENT), "把游戏改造为技能版国际象棋，直接实施并实测。")
        files = "# Files mentioned by the user:\n\n## a.png: /tmp/a.png\n\n## My request for Codex:\n修复登录超时"
        self.assertEqual(clean_prompt(files), "修复登录超时")

    def test_titles_prefer_host_title_then_real_request_then_folder(self):
        self.assertEqual(auto_title(["继续", "请帮我修复登录超时问题。"], "Login fix", "/p/app"), "Login fix")
        self.assertEqual(auto_title(["继续", "请帮我修复登录超时问题。"], None, "/p/app"), "修复登录超时问题")
        self.assertEqual(auto_title(["继续"], "https://example.com/x", "/p/app"), "app 中的会话")
        self.assertEqual(auto_title([SUGGESTION], None, None), "新会话")
        long = auto_title(["制作一个 PPT 用来向我讲解 VPN 或者翻墙方式的工作原理与常见协议，然后介绍我的例子"])
        self.assertLessEqual(len(long), 24)

    def test_reply_brief_strips_markdown_tables_and_links(self):
        reply = ("测完了。**目前不建议换机房；优先试 [DC6](http://x)。**\n\n| 机房 | 延迟 |\n|---|---|\n| A | 1 |\n"
                 "```sh\nping x\n```\n后续细节……")
        self.assertEqual(brief(reply), "测完了。目前不建议换机房；优先试 DC6。")
        self.assertEqual(node_summary("修复登录", "", "running"), "修复登录")
        self.assertEqual(node_summary("修复登录", "", "interrupted"), "已中断：修复登录")
        self.assertEqual(node_summary("修复登录", "", "abandoned"), "修复登录")
        self.assertEqual(node_summary("", "", "abandoned"), "仅记录到工具调用")


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.events = EventStore(self.directory)
        update_settings({"capture": {"history": "all"}}, self.directory)  # These tests follow the replies too.

    def send(self, name, minute, session="s1", turn="t1", **fields):
        payload = {"hook_event_name": name, "session_id": session, "thread_id": session, "turn_id": turn,
                   "cwd": "/Users/me/project", "timestamp": "2026-10-25T09:%02d:00Z" % minute,
                   "transcript_path": "/Users/me/.codex/sessions/rollout-%s.jsonl" % session}
        payload.update(fields)
        self.events.enqueue(payload)
        result = self.events.process_pending()
        self.assertEqual(result["failed"], 0)

    def task(self, session="s1"):
        runtime = self.events.task_runtime()
        task_id = next(key for key, value in runtime.items() if value["session_id"] == session)
        return self.events.store.task_get(task_id)["task"], runtime[task_id]

    def test_automated_sessions_are_classified_and_hidden_from_the_list(self):
        self.send("UserPromptSubmit", 1, session="auto", prompt=SUGGESTION)
        self.send("UserPromptSubmit", 2, session="real", prompt="修复导出")
        self.send("SessionStart", 3, session="empty", turn=None, source="startup")
        companion = Companion(self.directory, hook_inspector=lambda **_: {})
        tasks = {t["session_id"]: t for t in companion.state()["tasks"]}
        self.assertTrue(tasks["auto"]["hidden"] and tasks["auto"]["automated"])
        self.assertTrue(tasks["empty"]["hidden"])
        self.assertFalse(tasks["real"]["hidden"])
        # A person's explicit choice overrides the classification both ways.
        companion.call({"name": "task_set_visibility", "arguments": {"task_id": tasks["auto"]["id"], "visibility": "shown"}})
        companion.call({"name": "task_set_visibility", "arguments": {"task_id": tasks["real"]["id"], "visibility": "hidden"}})
        tasks = {t["session_id"]: t for t in companion.state()["tasks"]}
        self.assertFalse(tasks["auto"]["hidden"])
        self.assertTrue(tasks["real"]["hidden"])

    def test_defaults_follow_progress_but_never_replace_ai_or_user_text(self):
        self.send("UserPromptSubmit", 1, prompt="继续")
        self.assertEqual(self.task()[0]["title"], "project 中的会话")
        self.send("Stop", 2, last_assistant_message="好的。")
        self.send("UserPromptSubmit", 3, turn="t2", prompt=AMBIENT)
        task, runtime = self.task()
        self.assertEqual(task["title"], "把游戏改造为技能版国际象棋")
        # The first request is kept for display, but never presented as the goal.
        self.assertEqual(task["summary"], "")
        self.assertEqual(runtime["first_request"], "把游戏改造为技能版国际象棋，直接实施并实测。")
        self.assertEqual(runtime["visibility"], "visible")
        # An AI or user title is never overwritten by later defaults.
        with self.events.store._transaction(write=True) as db:
            db.execute("UPDATE tasks SET title='魔法国际象棋',summary='AI 写的目标' WHERE id=?", (task["id"],))
        self.send("UserPromptSubmit", 4, turn="t3", prompt="另一个完全不同的请求")
        task = self.task()[0]
        self.assertEqual((task["title"], task["summary"]), ("魔法国际象棋", "AI 写的目标"))
        self.events.store.task_update(task["id"], title="我的名字")
        self.events.refresh_auto_fields()
        self.assertEqual(self.task()[0]["title"], "我的名字")

    def test_scripted_codex_runs_are_automated_from_session_metadata(self):
        def rollout(name, meta):
            path = self.directory / (name + ".jsonl")
            path.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n{\"x\":1}\n")
            return str(path)
        cases = {"exec": {"originator": "codex_exec", "source": "exec"},
                 "child": {"originator": "Codex Desktop", "source": {"subagent": {"thread_spawn": {}}}},
                 "desk": {"originator": "Codex Desktop", "source": "vscode", "thread_source": "user"}}
        for minute, (session, meta) in enumerate(cases.items()):
            self.send("UserPromptSubmit", minute, session=session, prompt="生成一张图标",
                      transcript_path=rollout(session, meta))
        runtime = {value["session_id"]: value["visibility"] for value in self.events.task_runtime().values()}
        self.assertEqual(runtime, {"exec": "automated", "child": "automated", "desk": "visible"})

    def test_round_without_stop_is_marked_when_a_new_round_starts(self):
        self.send("UserPromptSubmit", 1, prompt="配置 .env")
        self.send("UserPromptSubmit", 2, turn="t2", prompt="换个方式")
        nodes = self.task()[0]["nodes"]
        self.assertEqual([n["summary"] for n in nodes], ["配置 .env", "换个方式"])
        self.send("SessionEnd", 3, turn=None)
        nodes = self.task()[0]["nodes"]
        self.assertEqual(nodes[-1]["summary"], "换个方式")

    def test_large_tool_output_is_bounded_on_import(self):
        self.send("UserPromptSubmit", 1, prompt="读日志")
        self.send("PostToolUse", 2, tool_name="Bash", tool_input={"command": "cat big.log"},
                  tool_response="A" * 500000 + "TAIL")
        event = [e for e in self.events.list_events() if e["event_name"] == "PostToolUse"][0]
        self.assertLess(len(json.dumps(event["payload"])), FIELD_LIMIT + 200)
        self.assertTrue(event["payload"]["tool_response"].endswith("TAIL"))
        self.assertEqual(event["raw_json"], "")
        small = {"a": "x", "b": {"c": [1, 2]}}
        self.assertEqual(compact_payload(small), small)

    def test_upgrade_compacts_and_rewrites_legacy_placeholders_with_backup(self):
        self.send("UserPromptSubmit", 1, prompt=AMBIENT)
        self.send("Stop", 2, last_assistant_message="## 完成\n\n已完成并实测，用时约 23 分钟。\n\n- 细节")
        task = self.task()[0]
        db = sqlite3.connect(str(self.directory / "task-trace.sqlite3"))
        legacy_prompt = AMBIENT
        db.execute("UPDATE tasks SET title=?,summary=?,status='已连接' WHERE id=?",
                   ("待归纳任务 · <in-app-browser-context", legacy_prompt, task["id"]))
        db.execute("UPDATE nodes SET summary=? WHERE task_id=?", ("## 完成\n\n已完成并实测……" * 50, task["id"]))
        db.execute("UPDATE capture_events SET payload_json=?,raw_json=? WHERE event_name='Stop'",
                   (json.dumps({"hook_event_name": "Stop", "session_id": "s1", "turn_id": "t1",
                                "last_assistant_message": "z" * 60000}), "r" * 60000))
        db.execute("DELETE FROM trace_meta")
        db.commit()
        db.close()
        upgraded = EventStore(self.directory)
        upgraded.stats()
        task = upgraded.store.task_get(task["id"])["task"]
        self.assertEqual(task["title"], "把游戏改造为技能版国际象棋")
        self.assertEqual(task["status"], "")
        self.assertTrue(task["nodes"][0]["summary"].startswith("把游戏改造为"))
        stop = [e for e in upgraded.list_events() if e["event_name"] == "Stop"][0]
        self.assertLess(len(stop["payload"]["last_assistant_message"]), FIELD_LIMIT + 100)
        self.assertEqual(len(list((self.directory / "backups").glob("task-trace-before-compaction-*.sqlite3"))), 1)


if __name__ == "__main__":
    unittest.main()
