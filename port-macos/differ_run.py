# SPDX-License-Identifier: Apache-2.0
"""Use the same process API on macOS and in the Linux container."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import NamedTuple, Optional

from signal_test import run_signals


class Result(NamedTuple):
    returncode: Optional[int]  # Negative for signals. Only a timeout has no status.
    stdout: bytes
    stderr: bytes


def run(command, ready=None, timeout=60):
    with tempfile.TemporaryDirectory() as cwd:
        if ready is not None:
            child = run_signals(command, cwd, ready, timeout)
        else:
            try:
                child = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL,
                                       capture_output=True, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                return Result(None, exc.stdout or b"", exc.stderr or b"")
        return Result(child.returncode, child.stdout, child.stderr)


def collect(programs, results, cases):
    for name, ready in cases.items():
        result = run([programs / name], ready.encode() if ready is not None else None)
        (results / f"{name}.out").write_bytes(result.stdout)
        (results / f"{name}.err").write_bytes(result.stderr)
        (results / f"{name}.json").write_text(json.dumps({"case": name, "returncode": result.returncode}))


def read(results, name):
    record = json.loads((results / f"{name}.json").read_text())
    status = record["returncode"]
    if record["case"] != name or (status is not None and (type(status) is not int or not -127 <= status <= 255)):
        raise ValueError(f"invalid process result for {name}: {record}")
    return Result(status, (results / f"{name}.out").read_bytes(), (results / f"{name}.err").read_bytes())


if __name__ == "__main__":
    collect(Path(sys.argv[1]), Path(sys.argv[2]), json.load(sys.stdin))
