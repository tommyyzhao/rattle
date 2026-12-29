#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the readiness protocol without a compiler or live service."""
import sys
import unittest

from signal_test import run_signals


def run(body, timeout=5):
    code = "import os, signal, sys, time\n" + body
    return run_signals([sys.executable, "-c", code], None, b"ready\n", timeout)


class SignalRunner(unittest.TestCase):
    def test_handled(self):
        result = run("""
signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(number))
os.write(1, b'rea')
time.sleep(0.03)
os.write(1, b'dy\\n')
signal.pause()
""")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (15, b"ready\n", b""))

    def test_signal_death(self):
        with self.assertRaisesRegex(ValueError, "status -15"):
            run("signal.signal(signal.SIGTERM, signal.SIG_DFL)\nprint('ready', flush=True)\nsignal.pause()")

    def test_extra_output(self):
        for out, err in [(b"ready\nextra", b""), (b"ready\n", b"extra")]:
            with self.subTest(out=out, err=err), self.assertRaisesRegex(ValueError, "status 15"):
                run(f"""
signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(number))
os.write(2, {err!r})
os.write(1, {out!r})
signal.pause()
""")

    def test_wrong_exit(self):
        with self.assertRaisesRegex(ValueError, "status 0"):
            run("""
signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(0))
print("ready", flush=True)
signal.pause()
""")

    def test_stderr_before_readiness_is_counted_without_blocking(self):
        with self.assertRaises(ValueError) as caught:
            run("""
signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(number))
sys.stderr.buffer.write(b'x' * 262144 + b'err-end')
sys.stderr.buffer.flush()
os.write(1, b'ready\\n')
signal.pause()
""")
        message = str(caught.exception)
        self.assertIn("status 15", message)
        self.assertIn("stderr 262151 bytes", message)
        self.assertIn("err-end", message)
        self.assertLess(len(message), 500)

    def test_large_output_after_term_has_bounded_diagnostics(self):
        with self.assertRaises(ValueError) as caught:
            run("""
def finish(number, frame):
    for stream, tag in [(sys.stdout, b'out-end'), (sys.stderr, b'err-end')]:
        stream.buffer.write(b'y' * 262144 + tag)
        stream.buffer.flush()
    sys.exit(number)
signal.signal(signal.SIGTERM, finish)
os.write(1, b'ready\\n')
signal.pause()
""")
        message = str(caught.exception)
        self.assertIn("extra stdout 262151 bytes", message)
        self.assertIn("stderr 262151 bytes", message)
        self.assertIn("out-end", message)
        self.assertIn("err-end", message)
        self.assertLess(len(message), 500)

    def test_wrong_or_incomplete_marker(self):
        for marker in ("wrong", "rea"):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "expected readiness"):
                run(f"sys.stdout.write({marker!r})")

    def test_deadlines(self):
        with self.assertRaisesRegex(ValueError, "waiting for readiness"):
            run("time.sleep(20)", timeout=0.5)
        with self.assertRaisesRegex(ValueError, "timeout after TERM"):
            run("signal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('ready', flush=True)\ntime.sleep(20)",
                timeout=1)


if __name__ == "__main__":
    unittest.main()
