#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the replay harness with workers that produce identical final bytes."""
from pathlib import Path
import tempfile
import unittest

from replay_checks import check_stream


class Replies(unittest.TestCase):
    def run_worker(self, body):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "worker"
            worker.write_text("#!/usr/bin/env python3\nimport sys\nf = sys.stdin.buffer\nf.readline()\n" + body)
            worker.chmod(0o755)
            check_stream(worker, b"a", b"b", b"c", b"7\n8\n9\n", timeout=2)

    def test_each_reply_before_next_input(self):
        self.run_worker("print(7, flush=True); f.readline(); print(8, flush=True); f.read(); print(9)")

    def test_partial_reply_cannot_unlock_the_next_record(self):
        with self.assertRaises(TimeoutError):
            self.run_worker("print(7, end='', flush=True); f.read(); print('\\n8\\n9')")

    def test_middle_reply_cannot_wait_for_eof(self):
        with self.assertRaises(TimeoutError):
            self.run_worker("print(7, flush=True); f.read(); print('8\\n9')")


if __name__ == "__main__":
    unittest.main()
