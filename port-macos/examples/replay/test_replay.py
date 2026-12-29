# SPDX-License-Identifier: Apache-2.0
"""Build an independent language of all valid histories, then test the CLI."""
import os
from pathlib import Path
import select
import subprocess
import sys
import time


def histories():
    # Generate whole paths by expanding a grammar rather than replaying events.
    valid = {}
    def stage(prefix, step, first):
        if step == 3:
            valid[prefix] = "completed"
            return
        name = ("ingest", "aggregate", "compress")[step]
        for attempt in range(first, first + 3):
            valid[prefix] = f"run {name} {attempt}"
            valid[prefix + f"C{attempt}"] = "cancelled"
            stage(prefix + f"S{attempt}", step + 1, attempt + 1)
            prefix += f"F{attempt}"
            if attempt == first + 2:
                valid[prefix] = "failed"
            else:
                valid[prefix] = f"wait {attempt + 1}"
                valid[prefix + f"C{attempt + 1}"] = "cancelled"
                prefix += f"T{attempt + 1}"
    stage("", 0, 1)
    return valid


def check(exe, data, expected):
    actual = subprocess.run([exe], input=data, capture_output=True, check=True, timeout=10)
    assert not actual.stderr, actual.stderr[:300]
    want = b"".join(line.encode() + b"\n" for line in expected)
    if actual.stdout != want:
        i = next((i for i, (a, b) in enumerate(zip(actual.stdout, want)) if a != b),
                 min(len(actual.stdout), len(want)))
        raise AssertionError((i, actual.stdout[i:i+40], want[i:i+40]))


def interactive(exe):
    # Keep stdin open until we get each reply. A trailing partial event must
    # survive the read boundary without producing its own reply yet.
    proc = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, bufsize=0)
    try:
        for request, reply in [(b"S1F2\nS", b"wait 3\n"), (b"1S2S3\n", b"completed\n"),
                               (b"\nS", b"run ingest 1\n")]:
            proc.stdin.write(request)
            deadline = time.monotonic() + 5
            got = b""
            while len(got) < len(reply):
                ready, _, _ = select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))
                assert ready, ("no reply before EOF", request, got)
                chunk = os.read(proc.stdout.fileno(), 4096)
                assert chunk, ("early EOF", request, got)
                got += chunk
            assert got == reply, (request, got, reply)
        out, err = proc.communicate(timeout=5)
        assert (proc.returncode, out, err) == (0, b"invalid\n", b"")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


def main(exe):
    valid = histories()
    cases = dict(valid)
    for prefix in valid:
        for event in "SFCTX":
            cases[prefix + event] = "invalid"
            for digit in "0123456789x":
                line = prefix + event + digit
                cases[line] = valid.get(line, "invalid")
    check(exe, ("\n".join(cases) + "\n").encode(), list(cases.values()))
    check(exe, b"", [])
    check(exe, b"S1F2T3S3S4", ["completed"])
    check(exe, b"\x00\xff\nS1S", ["invalid", "invalid"])
    check(exe, b"x" * 4094 + b"\nS1F2T3\n", ["invalid", "run aggregate 3"])
    check(exe, b"\n" * 4096 + b"S1", [valid[""]] * 4096 + [valid["S1"]])
    interactive(exe)
    print(f"{len(valid)} valid histories, {len(cases) - len(valid)} invalid extensions, EOF, split reads and open pipes passed")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    main(Path(sys.argv[1]).resolve())
