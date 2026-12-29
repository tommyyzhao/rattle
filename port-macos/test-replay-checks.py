#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the replay harness with workers that produce identical final bytes."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from replay_checks import check_stream, exchange


class Replies(unittest.TestCase):
    def run_worker(self, body):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "worker"
            worker.write_text("#!/usr/bin/env python3\nimport sys\nf = sys.stdin.buffer\nf.readline()\n" + body)
            worker.chmod(0o755)
            check_stream(worker, b"a", b"b", b"c", b"7\n8\n9\n", timeout=2)

    def test_each_reply_before_next_input(self):
        self.run_worker("print(7, flush=True); f.readline(); print(8, flush=True); f.read(); print(9)")

    def test_preloaded_reply_with_unsent_request(self):
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as sink, tempfile.TemporaryFile() as err:
            source.write(b"8\n")
            source.seek(0)
            child = SimpleNamespace(args=["worker"], stdin=sink, stdout=source, stderr=err)
            with self.assertRaisesRegex(ValueError, "before request"):
                exchange(child, b"b\r\n", b"8\n", 2)
            with self.assertRaises(TimeoutError):
                exchange(child, b"b\r\n", b"8\n", 0)

    def test_excess_output_is_rejected_before_waiting_for_exit(self):
        for stream in ("stdout", "stderr"):
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                self.run_worker("print(7, flush=True); f.readline(); print(8, flush=True); f.read(); "
                                f"print(9, flush=True); sys.{stream}.buffer.write(b'x' * 131072); "
                                "import time; time.sleep(10)")

    def test_stderr_during_request(self):
        with self.assertRaises(ValueError):
            self.run_worker("sys.stderr.buffer.write(b'x' * 131072); f.read()")

    def test_exit_after_correct_replies(self):
        with self.assertRaises(ValueError):
            self.run_worker("print(7, flush=True); f.readline(); print(8, flush=True); f.read(); print(9); sys.exit(1)")

    def test_partial_reply_cannot_unlock_the_next_record(self):
        with self.assertRaises(TimeoutError):
            self.run_worker("print(7, end='', flush=True); f.read(); print('\\n8\\n9')")

    def test_middle_reply_cannot_wait_for_eof(self):
        with self.assertRaises(TimeoutError):
            self.run_worker("print(7, flush=True); f.read(); print('8\\n9')")


if __name__ == "__main__":
    unittest.main()
