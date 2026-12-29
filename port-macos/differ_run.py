# SPDX-License-Identifier: Apache-2.0
"""Use the same process API on macOS and in the Linux container."""
from hashlib import sha256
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


def same_output(program, left, right):
    if left.returncode is None or left.returncode != right.returncode or left.stderr != right.stderr:
        return False
    if program == "programs/printers/src/main.rt":
        # Each thread writes twice. Only the order between threads can vary.
        return all(r.stdout.translate(None, b"xy") == b"ab" and r.stdout.translate(None, b"ab") == b"xy"
                   for r in (left, right))
    return left.stdout == right.stdout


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


def unique_keys(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError(f"duplicate key: {key}")
        record[key] = value
    return record


def request_digest(request):
    return sha256(json.dumps(request, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def summary(result):
    return {"returncode": result.returncode, "stdout_sha256": sha256(result.stdout).hexdigest(),
            "stderr_sha256": sha256(result.stderr).hexdigest()}


def collect(programs, results, cases):
    for name, request in cases.items():
        # Only a published status makes the two byte streams readable as a pair.
        status = results / f"{name}.json"
        status.unlink(missing_ok=True)
        identity = {}
        if isinstance(request, dict):
            if sha256((programs / name).read_bytes()).hexdigest() != request["program_sha256"]:
                raise ValueError(f"changed guest executable for {name}")
            ready = request["ready"]
            identity["request_sha256"] = request_digest(request)
        else:
            ready = request  # standalone runner protocol
        result = run([programs / name], ready.encode() if ready is not None else None)
        (results / f"{name}.out").write_bytes(result.stdout)
        (results / f"{name}.err").write_bytes(result.stderr)
        pending = results / f"{name}.json.tmp"
        pending.write_text(json.dumps({"case": name, **identity, **summary(result)}))
        pending.replace(status)


def read(results, name, request=None):
    record = json.loads((results / f"{name}.json").read_text(), object_pairs_hook=unique_keys)
    if not isinstance(record, dict) or record.get("case") != name or "returncode" not in record:
        raise ValueError(f"invalid process result for {name}: {record}")
    if request is None and "request_sha256" in record:
        raise ValueError(f"expected a guest request for {name}")
    if request is not None and record.get("request_sha256") != request_digest(request):
        raise ValueError(f"guest request mismatch for {name}")
    status = record["returncode"]
    if status is not None and (type(status) is not int or not -127 <= status <= 255):
        raise ValueError(f"invalid process result for {name}: {record}")
    out = (results / f"{name}.out").read_bytes()
    err = (results / f"{name}.err").read_bytes()
    if record.get("stdout_sha256") != sha256(out).hexdigest() or record.get("stderr_sha256") != sha256(err).hexdigest():
        raise ValueError(f"inconsistent process output for {name}")
    return Result(status, out, err)


if __name__ == "__main__":
    collect(Path(sys.argv[1]), Path(sys.argv[2]), json.load(sys.stdin, object_pairs_hook=unique_keys))
