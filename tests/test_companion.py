import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/task-trace"))
from companion import Companion, make_http_server
from collector import collect
from settings import update_settings


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from settings import update_settings
        update_settings({'ai': {'scope': 'all'}}, self.tmp.name)
        self.app = Companion(self.tmp.name, hook_inspector=lambda **_: {})
        self.httpd = make_http_server(companion=self.app)
        self.worker = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.worker.start()
        self.origin = 'http://127.0.0.1:%d' % self.httpd.server_port

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.worker.join()
        self.tmp.cleanup()

    def request(self, path, payload=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=5)
        actual = {'Origin': self.origin, 'Content-Type': 'application/json'}
        actual.update(headers or {})
        conn.request('POST' if payload is not None else 'GET', path,
                     json.dumps(payload) if payload is not None else None, actual)
        response = conn.getresponse()
        status, body = response.status, response.read()
        conn.close()
        return status, json.loads(body) if path.startswith('/api/') or status != 200 else body

    def test_real_collector_drains_updates_runtime_and_survives_restart(self):
        for event in [
            {'hook_event_name': 'UserPromptSubmit', 'prompt': '实现外部组件'},
            {'hook_event_name': 'Stop', 'last_assistant_message': '已验证采集，等待界面验收'}]:
            payload = dict(event, thread_id='fixture-chat', turn_id='turn-1', cwd='/tmp/project-a')
            self.assertTrue(collect(payload, data_dir=self.tmp.name, environ={})['captured'])
        self.app.drain()
        state = self.request('/api/state')[1]
        self.assertEqual(len(state['tasks']), 1)
        task = state['tasks'][0]
        self.assertEqual(task['runtime_state'], 'awaiting_user')
        self.assertEqual(task['summary_state'], 'awaiting_harness')
        self.assertEqual(state['capture']['received_count'], 2)
        full = self.request('/api/call', {'name':'task_get','arguments':{'task_id':task['id']}})[1]['structuredContent']['task']
        self.assertEqual(len(full['nodes']), 1)
        self.assertIn('实现外部组件', full['nodes'][0]['sources'][0]['excerpt'])
        new_app = Companion(self.tmp.name)
        self.assertEqual(new_app.state()['tasks'][0]['id'], task['id'])
        self.assertEqual(new_app.state()['tasks'][0]['summary_state'], 'awaiting_harness')
        self.assertFalse(new_app.events.pending_summaries())

    def test_harness_identity_and_task_pin_survive_service_restart(self):
        for harness in ('codex', 'claude-code'):
            for event in (
                {'hook_event_name': 'UserPromptSubmit', 'prompt': harness + ' work'},
                {'hook_event_name': 'Stop', 'last_assistant_message': harness + ' finished'},
            ):
                payload = dict(event, session_id='same-session', turn_id='same-turn',
                               prompt_id='same-turn', cwd='/tmp/shared-project')
                self.assertTrue(collect(payload, data_dir=self.tmp.name, environ={},
                                        harness=harness)['captured'])
        self.app.drain()
        tasks = self.request('/api/state')[1]['tasks']
        self.assertEqual(len(tasks), 2)
        self.assertEqual({task['harness'] for task in tasks}, {'codex', 'claude-code'})
        self.assertEqual({task['session_id'] for task in tasks}, {'same-session'})
        codex = next(task for task in tasks if task['harness'] == 'codex')
        response = self.request('/api/call', {'name': 'task_pin', 'arguments': {
            'task_id': codex['id'], 'pinned': True,
        }})[1]
        self.assertFalse(response.get('isError', False))
        self.assertTrue(response['structuredContent']['task']['pinned'])
        self.assertEqual(response['structuredContent']['task']['harness'], 'codex')
        self.assertEqual(self.request('/api/state')[1]['tasks'][0]['id'], codex['id'])
        restored = Companion(self.tmp.name).state()['tasks']
        self.assertEqual(restored[0]['id'], codex['id'])
        self.assertTrue(restored[0]['pinned'])
        self.assertTrue(all(task['node_count'] == 1 for task in restored))

    def test_origin_host_content_type_and_payload_guards(self):
        self.assertEqual(self.request('/api/settings', {}, {'Origin':'https://untrusted.test'})[0],403)
        self.assertEqual(self.request('/api/state', headers={'Host':'untrusted.test'})[0],403)
        self.assertEqual(self.request('/api/state', headers={'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(self.request('/api/settings', {}, {'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.request('/api/settings', [1])[0],400)

    def test_external_page_and_health_are_real(self):
        self.assertEqual(self.request('/api/health')[1]['version'],'0.7.0')
        self.assertIn('<title>任务脉络</title>'.encode(),self.request('/')[1])
        self.assertEqual(self.request('/../settings.json')[0],404)
        state=self.request('/api/state')[1]
        self.assertFalse(state['capture']['configured'])
        self.assertEqual(state['capture']['trust'],'unknown')
        self.assertEqual(state['tasks'],[])


if __name__ == '__main__':
    unittest.main()
