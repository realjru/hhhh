"""Generated host configurations invoke the real collector into an isolated inbox."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/task-trace'))
from events import EventStore


def commands(value):
    if isinstance(value, dict):
        if isinstance(value.get('command'), str):
            yield value['command']
        for child in value.values():
            yield from commands(child)
    elif isinstance(value, list):
        for child in value:
            yield from commands(child)


class GeneratedHookCommandsTests(unittest.TestCase):
    def test_four_native_configuration_commands_capture_disjoint_sessions(self):
        with tempfile.TemporaryDirectory(prefix='task trace hooks ') as temporary:
            directory = Path(temporary)
            env = dict(os.environ, TASK_TRACE_DATA_DIR=str(directory / 'data'))
            from settings import update_settings
            update_settings({'ai': {'scope': 'all'}}, directory / 'data')
            env.pop('TASK_TRACE_INTERNAL', None)
            # A project path outside the temp folder (temp folders are treated as scratch).
            project = '/Users/example/project'
            common = {'session_id': 'same-session', 'cwd': project}
            fixtures = {
                'codex': [
                    dict(common, hook_event_name='UserPromptSubmit', turn_id='round-1', prompt='Codex input'),
                    dict(common, hook_event_name='Stop', turn_id='round-1', last_assistant_message='Codex result'),
                ],
                'claude-code': [
                    dict(common, hook_event_name='UserPromptSubmit', prompt_id='round-1', prompt='Claude input'),
                    dict(common, hook_event_name='Stop', prompt_id='round-1', last_assistant_message='Claude result'),
                ],
                'cursor': [
                    {'hook_event_name': 'beforeSubmitPrompt', 'conversation_id': 'same-session',
                     'generation_id': 'round-1', 'workspace_roots': [project], 'prompt': 'Cursor input'},
                    {'hook_event_name': 'afterAgentResponse', 'conversation_id': 'same-session',
                     'generation_id': 'round-1', 'text': 'Cursor result'},
                    {'hook_event_name': 'stop', 'conversation_id': 'same-session',
                     'generation_id': 'round-1', 'status': 'completed'},
                ],
                'gemini-cli': [
                    dict(common, hook_event_name='BeforeAgent', prompt='Gemini input'),
                    dict(common, hook_event_name='AfterAgent', prompt='Gemini input', prompt_response='Gemini result'),
                ],
            }
            for harness, events in fixtures.items():
                target = directory / (harness + '.json')
                preview = subprocess.run(
                    [sys.executable, str(ROOT / 'scripts/configure-harness.py'),
                     '--harness', harness, '--config', str(target)],
                    check=True, text=True, capture_output=True, env=env,
                )
                report = json.loads(preview.stdout)
                self.assertFalse(target.exists(), 'Preview must not install configuration')
                for payload in events:
                    registered = list(commands(report['hooks'][payload['hook_event_name']]))
                    self.assertEqual(len(registered), 1)
                    result = subprocess.run(shlex.split(registered[0]), input=json.dumps(payload),
                                            check=True, text=True, capture_output=True, env=env)
                    self.assertEqual(result.stderr, '')
                    expected = {'continue': True} if payload['hook_event_name'] == 'beforeSubmitPrompt' else {}
                    reply = json.loads(result.stdout)
                    if payload['hook_event_name'] in ('UserPromptSubmit', 'BeforeAgent'):
                        self.assertIn('trace_checkpoint.py', reply['hookSpecificOutput']['additionalContext'])
                        self.assertEqual(reply['hookSpecificOutput']['hookEventName'], payload['hook_event_name'])
                        self.assertNotIn('decision', reply)
                    else:
                        self.assertEqual(reply, expected)
            __import__('settings').update_settings({"capture": {"history": "all"}}, directory / 'data')  # These tests follow the replies too.
            inbox = EventStore(directory / 'data')
            outcome = inbox.process_pending()
            self.assertEqual(outcome['failed'], 0)
            self.assertEqual(outcome['deferred'], 0)
            tasks = inbox.store.task_list()['tasks']
            self.assertEqual(len(tasks), 4)
            runtime = inbox.task_runtime()
            self.assertEqual({item['harness'] for item in runtime.values()}, set(fixtures))
            self.assertEqual({item['session_id'] for item in runtime.values()}, {'same-session'})
            for task in tasks:
                full = inbox.store.task_get(task['id'])['task']
                self.assertEqual(len(full['nodes']), 1)
                self.assertIn('input', full['nodes'][0]['sources'][0]['excerpt'])
                self.assertIn('result', full['nodes'][0]['sources'][0]['excerpt'])


if __name__ == '__main__':
    unittest.main()
