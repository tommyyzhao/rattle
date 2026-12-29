#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import json
import signal
from subprocess import CompletedProcess, TimeoutExpired
import sys
import unittest
from unittest.mock import patch

from edge_outcome import EdgeRunError, outcome, run_case

message = b"panicked at /tmp/test.rs:13:27:\nexpected 0x12345678 after 120ms\n"


def key(code, err=b"", out=b"ok", runtime="rattle", program="dots"):
    return outcome(CompletedProcess([], code, out, err), runtime, program)


class EdgeOutcomes(unittest.TestCase):
    def test_matching_panics(self):
        rust = b"\nthread 'main' (123) " + message + b"note: run with \x60RUST_BACKTRACE=1\x60 to display a backtrace\n"
        self.assertEqual(key(101, rust, runtime="rust"), key(-signal.SIGILL, message))
        self.assertEqual(key(101, rust, runtime="rust"), key(-signal.SIGILL, b"thread 'main' " + message))

    def test_unexpected_failure(self):
        for runtime in ("rust", "rattle"):
            for code in (1, 15, 134, -signal.SIGABRT, -signal.SIGTERM, -signal.SIGILL, 101):
                with self.subTest(runtime=runtime, code=code), self.assertRaises(ValueError):
                    key(code, runtime=runtime)
        for code in (0, 1, 101, -signal.SIGABRT):
            with self.assertRaises(ValueError):
                key(code, message)

    def test_bad_diagnostics(self):
        for bad in (message * 2, message.replace(b":27:", b":"), message.split(b"\n")[0] + b"\n\n",
                    message.replace(b"13:27", b"0:0"), message + b"unrelated error\n"):
            with self.assertRaises(ValueError):
                key(-signal.SIGILL, bad)

    def test_bytes_and_locations(self):
        changed = message.replace(b":27:", b":28:")
        self.assertNotEqual(key(-signal.SIGILL, message), key(-signal.SIGILL, changed))
        self.assertEqual(key(-signal.SIGILL, message, program="guards"),
                         key(-signal.SIGILL, changed, program="guards"))
        self.assertNotEqual(key(-signal.SIGILL, message), key(-signal.SIGILL, message.replace(b"120", b"121")))
        self.assertNotEqual(key(0, out=b"\xff"), key(0, out=b"\xfe"))
        self.assertNotEqual(key(0, out=message), key(-signal.SIGILL, message, out=b""))


class EdgeRuns(unittest.TestCase):
    def failure(self, command, **kwargs):
        with self.assertRaises(EdgeRunError) as caught:
            run_case(command, "rattle", "dots", 7, **kwargs)
        record = json.loads(json.dumps(caught.exception.record))
        self.assertEqual(record["schema"], "rattle.edge-run-failure.v1")
        self.assertEqual((record["runtime"], record["program"], record["case"]), ("rattle", "dots", 7))
        self.assertGreaterEqual(record["elapsed_ns"], 0)
        return record

    def test_signal_is_neither_shell_status_nor_evidence_of_oom(self):
        for status, kind, number in [(-signal.SIGKILL, "signal", 9), (137, "nonzero_exit", None),
                                     (-signal.SIGILL, "signal", 4)]:
            with self.subTest(status=status), patch("subprocess.run", return_value=CompletedProcess(
                    [], status, b"", b"")):
                record = self.failure(["demo"])
                self.assertEqual((record["kind"], record["returncode"], record["signal"]),
                                 (kind, status, number))

    def test_wall_timeout_keeps_partial_stderr(self):
        with patch("subprocess.run", side_effect=TimeoutExpired(["demo"], 3, stderr=b"\xff")) as run:
            record = self.failure(["demo"], timeout=3)
        self.assertEqual(run.call_args.kwargs["timeout"], 3)
        self.assertEqual((record["kind"], record["wall_limit_seconds"]), ("wall_timeout", 3))
        self.assertIsNone(record["signal"])
        self.assertIsNone(record["returncode"])
        self.assertEqual(record["stderr_head_hex"], "ff")

    def test_real_process_and_launch_error(self):
        cmd = [sys.executable, "-c"]
        self.assertEqual(run_case(cmd + ["print(42)"], "rust", "dots", 7), (b"42\n", None))
        record = self.failure(cmd + ["import sys; sys.stderr.buffer.write(bytes(range(256)))"])
        self.assertEqual((record["kind"], record["returncode"]), ("unexpected_stderr", 0))
        self.assertEqual(bytes.fromhex(record["stderr_head_hex"]), bytes(range(240)))
        self.assertTrue(record["stderr_truncated"])
        missing = self.failure([sys.executable + "/missing"])
        self.assertEqual(missing["kind"], "host_error")
        self.assertIsNone(missing["returncode"])

    def test_recognized_panic_remains_comparable(self):
        with patch("subprocess.run", return_value=CompletedProcess([], -signal.SIGILL, b"ok", message)):
            self.assertEqual(run_case(["demo"], "rattle", "dots", 7), key(-signal.SIGILL, message))


if __name__ == "__main__":
    unittest.main()
