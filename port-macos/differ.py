#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""differ.py [TEST_ROOT_SUBSTRING]: compare macOS execution against Linux/amd64 in Docker."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

from check_elf import check_elf
from differ_run import read, run
from edge_outcome import outcome

P = Path(__file__).resolve().parent
TREE = P / "build/tree"
LIB = {"core": "", "os": ",core", "access": ",core,os", "heap": ",core,access,os",
       "global": ",core", "alloc": ",core,global", "std": ",core,access,alloc,global,heap,os"}
SIGNALS = "tests/programs/linux/signals/src/main.rt"
# The six documented exceptions in tests/first_programs/README.md.
PANICS = {f"tests/first_programs/{name}/src/main.rt" for name in (
    "bowling_night", "dungeon_crawl", "grocery_receipt", "matrix_product", "meter_ring_buffer", "weekly_timesheet")}


def discover(want):
    for kind in ("library", "language", "programs", "dialect", "panic", "main", "first_programs", "random", "unproved"):
        for path in (P.parent / "rattle/tests" / kind).rglob("*.r[ts]"):
            root = str(path.relative_to(P.parent / "rattle"))
            if want in root and re.search(r"^(pub )?(total )?fn main\(\)", (TREE / root).read_text(errors="replace"), re.M):
                yield root


def compile_pair(root, name, out):
    commands = {
        "mac": [P / "dist/bin/rattlec", root, "--name", name, "-o", out / "mac" / name],
        "x86": [P / "build/rattle", "build", "--unproved", "--target", "x86_64-linux",
                "--crate-name", name, "--output", out / "x86" / name,
                "--library-crates", ",".join(LIB), "--threads", "2",
                *[f"{c}=library/{c}/src/lib.rt{d}" for c, d in LIB.items()], f"{name}={root},core,std"],
    }
    for side, args in commands.items():
        child = subprocess.run(args, cwd=TREE, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
        if child.returncode:
            reason = child.stderr.decode(errors="replace").splitlines()
            return f"{side} compiler status {child.returncode}: {reason[0] if reason else ''}"
    check_elf(out / "x86" / name)
    return None


def linux(out, cases):
    # Only completed pairs are admitted, never a partial file left by a failed compiler.
    subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--platform", "linux/amd64",
                    "-v", f"{out}/x86:/programs:ro", "-v", f"{out}/results:/results",
                    "-v", f"{P}/differ_run.py:/runner/differ_run.py:ro",
                    "-v", f"{P}/signal_test.py:/runner/signal_test.py:ro",
                    "rattle-builder-amd64", "python3", "/runner/differ_run.py", "/programs", "/results"],
                   input=json.dumps(cases).encode(), check=True)


def agree(root, mac, x86):
    if mac.returncode is None or mac != x86:
        return False
    if root in PANICS:
        if mac.returncode != -signal.SIGILL:
            return False
        try:
            outcome(mac, "rattle", root)
        except ValueError:
            return False
        return mac.stdout == (TREE / root).parents[1].joinpath("expected.txt").read_bytes()
    # A pair of crashes is never evidence of agreement.
    return mac.returncode >= 0


def describe(result):
    code = result.returncode
    status = "timeout" if code is None else f"signal {-code}" if code < 0 else f"exit {code}"
    return f"{status} stdout={result.stdout[-150:]!r} stderr={result.stderr[-200:]!r}"


def compare(roots, out):
    if not roots:
        sys.exit("no matching test programs")
    for folder in ("mac", "x86", "results"):
        (out / folder).mkdir()

    def one(pair):
        name, root = pair
        failure = compile_pair(root, name, out)
        if failure:
            return failure, None, None
        ready = (TREE / SIGNALS).parents[1].joinpath("output").read_bytes() if root == SIGNALS else None
        return None, run([out / "mac" / name], ready), ready

    names = {f"t{i}": root for i, root in enumerate(roots)}
    cases, mac = {}, {}
    with ThreadPoolExecutor(int(os.environ.get("RATTLE_JOBS", "8"))) as pool:
        for name, (failure, result, ready) in zip(names, pool.map(one, names.items())):
            if failure:
                print(f"skip  {names[name]}: {failure}")
                continue
            cases[name] = ready.decode() if ready is not None else None
            mac[name] = result
    if not cases:
        sys.exit(f"all {len(roots)} programs skipped")
    linux(out, cases)
    different = 0
    for name in cases:
        x86 = read(out / "results", name)
        if not agree(names[name], mac[name], x86):
            different += 1
            print(f"DIFF  {name} {names[name]}: mac {describe(mac[name])} x86 {describe(x86)}")
    skipped = len(roots) - len(cases)
    print(f"{len(cases) - different} same, {different} differ, {skipped} skipped (Linux/amd64 via Docker)")
    return int(bool(different or skipped))


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    selected = sorted(discover(sys.argv[1] if len(sys.argv) > 1 else ""))
    with tempfile.TemporaryDirectory(prefix="differ-", dir=P / "build") as folder:
        sys.exit(compare(selected, Path(folder)))
