# SPDX-License-Identifier: Apache-2.0
"""Termination policy for the macOS edges suite. Rust supplies the reference outcome."""
import re
import signal
import subprocess
import time


class EdgeRunError(Exception):
    """The child did not yield a comparable result."""

    def __init__(self, record):
        self.record = record
        super().__init__(record["kind"])


def run_case(command, runtime, program, case, *, env=None, timeout=60):
    """Compare only normal results and recognized panics. Record observed failures."""
    start = time.monotonic_ns()
    status = signum = detail = None
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        # The runner killed the child. Do not attribute that signal to the program.
        kind, stderr = "wall_timeout", exc.stderr or b""
    except OSError as exc:
        kind, stderr = "host_error", b""
        detail = str(exc)
    else:
        try:
            return outcome(result, runtime, program)
        except ValueError as exc:
            status, stderr = result.returncode, result.stderr
            detail = str(exc)
            if status < 0:
                kind, signum = "signal", -status
            else:
                kind = "nonzero_exit" if status else "unexpected_stderr"
    raise EdgeRunError({
        "schema": "rattle.edge-run-failure.v1", "program": program, "case": case,
        "runtime": runtime, "kind": kind, "returncode": status, "signal": signum,
        "wall_limit_seconds": timeout, "elapsed_ns": time.monotonic_ns() - start,
        "stderr_head_hex": stderr[:240].hex(), "stderr_truncated": len(stderr) > 240,
        "detail": detail,
    })


def outcome(result, runtime, program):
    """Keep stdout separate from a single well-formed panic, or reject the run."""
    status, data = result.returncode, result.stderr
    if status == 0 and not data:
        return result.stdout, None

    # On macOS arm64 Rattle reports a panic and then traps. A bare SIGILL
    # means a crash, even if the other binary trapped too.
    expected = {"rust": 101, "rattle": -signal.SIGILL}[runtime]
    if status != expected:
        raise ValueError(f"{runtime}: unexpected status {status}, stderr {data[:240]!r}")
    data = re.sub(rb"^\n?thread 'main' (?:\(\d+\) )?", b"", data)
    if runtime == "rust":
        data = re.sub(rb"\nnote: run with \x60RUST_BACKTRACE=1\x60[^\n]*\n?\Z", b"\n", data)
    match = re.fullmatch(rb"panicked at ([^\n]+):([1-9]\d*):([1-9]\d*):\n([^\n]+)\n?", data)
    if not match:
        raise ValueError(f"{runtime}: malformed panic, stderr {result.stderr[:240]!r}")
    source, line, column, reason = match.groups()
    # Nested Vec indexing can point to different columns in guards.rs.
    return result.stdout, (source.rsplit(b"/", 1)[-1], line, None if program == "guards" else column, reason)
