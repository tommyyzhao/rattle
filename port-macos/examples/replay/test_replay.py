# SPDX-License-Identifier: Apache-2.0
"""Build an independent language of all valid histories, then test the CLI."""
from pathlib import Path
import subprocess
import sys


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
    actual = subprocess.run([exe], input=data, capture_output=True, check=True)
    assert not actual.stderr, actual.stderr[:300]
    lines = actual.stdout.decode().splitlines()
    assert len(lines) == len(expected), (len(lines), len(expected))
    for i, (got, want) in enumerate(zip(lines, expected)):
        assert got == want, (i, data.split(b"\n")[i], got, want)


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
    print(f"{len(valid)} valid histories, {len(cases) - len(valid)} invalid extensions, EOF and split reads passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
