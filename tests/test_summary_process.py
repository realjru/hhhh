import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins/task-trace'))
from store import Store
from summarizer import run_codex_summary


class SummaryProcessTests(unittest.TestCase):
    def test_timeout_reaps_a_stalled_model_process(self):
        self._check_cleanup(False)

    def test_shutdown_cancels_and_reaps_model_process(self):
        self._check_cleanup(True)

    def _check_cleanup(self, cancellation):
        created = []
        actual_popen = subprocess.Popen
        def spawn(command, **kwargs):
            self.assertIn('--ephemeral', command)
            self.assertEqual(kwargs['env']['TASK_TRACE_INTERNAL'], '1')
            self.assertNotIn('CODEX_THREAD_ID', kwargs['env'])
            process = actual_popen([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
            created.append(process)
            return process
        cancel = threading.Event()
        if cancellation:
            cancel.set()
        with tempfile.TemporaryDirectory() as directory:
            task = Store(directory).task_create('测试')['task']
            started = time.monotonic()
            with mock.patch('summarizer.shutil.which', return_value='/fixture/codex'), mock.patch('summarizer.subprocess.Popen', side_effect=spawn):
                with self.assertRaisesRegex(RuntimeError, '停止' if cancellation else '超时'):
                    run_codex_summary(task, directory, timeout=.1, cancel=cancel)
            self.assertLess(time.monotonic() - started, 5)
            self.assertIsNotNone(created[0].poll())
            with self.assertRaises(ProcessLookupError):
                os.kill(created[0].pid, 0)
            self.assertEqual(list((Path(directory) / 'summary-work').iterdir()), [])


if __name__ == '__main__':
    unittest.main()
