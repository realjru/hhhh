import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/task-trace"
sys.path.insert(0, str(PLUGIN))
from preview import make_http_server


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_http_server(0, self.tmp.name)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def call(self, name, args=None, origin=None):
        return urlopen(Request(self.url + "/api/call", data=json.dumps({"name": name, "arguments": args or {}}).encode(), headers={"Content-Type": "application/json", "Origin": origin or self.url}), timeout=5)

    def test_real_state_shared_across_requests(self):
        with self.call("task_create", {"title": "HTTP integration"}) as r:
            task = json.load(r)["structuredContent"]["task"]
        with self.call("task_get", {"task_id": task["id"]}) as r:
            self.assertEqual(json.load(r)["structuredContent"]["task"]["title"], "HTTP integration")

    def test_cross_origin_write_rejected(self):
        with self.assertRaises(HTTPError) as error:
            self.call("task_create", {"title": "must not save"}, "https://example.com")
        self.assertEqual(error.exception.code, 403)
        with self.call("task_list") as r:
            self.assertEqual(json.load(r)["structuredContent"]["tasks"], [])

    def test_no_directory_exposure(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(self.url + "/server.py", timeout=5)
        self.assertEqual(error.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
