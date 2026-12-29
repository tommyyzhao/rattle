#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import signal
from subprocess import CompletedProcess
import unittest

from edge_outcome import outcome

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


if __name__ == "__main__":
    unittest.main()
