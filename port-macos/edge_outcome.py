# SPDX-License-Identifier: Apache-2.0
"""Termination policy for the macOS edges suite. Rust supplies the reference outcome."""
import re
import signal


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
