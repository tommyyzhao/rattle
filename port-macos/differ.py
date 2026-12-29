#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare macOS execution against Linux/amd64 in Docker."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

from check_elf import check_elf
from differ_run import read, run, same_output, summary
from edge_outcome import outcome
from o3_shards import canonical, digest, source_snapshot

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


def inventory(roots, *, source_tree=False):
    """Portable case identities, independent of the local executable names."""
    programs = {}
    for root in sorted(roots):
        if root in programs:
            raise ValueError(f"duplicate test program: {root}")
        path = TREE / root
        case = {"source_sha256": digest(path), "mode": "ordinary"}
        if root == SIGNALS:
            case.update(mode="signals", fixture_sha256=digest(path.parents[1] / "output"))
        elif root in PANICS:
            case.update(mode="panic", fixture_sha256=digest(path.parents[1] / "expected.txt"))
        programs[root] = case
    if not programs:
        sys.exit("no matching test programs")
    if source_tree:
        return {"schema": "rattle.differ-selection.v2", "programs": programs,
                "sources": source_snapshot(P.parent, TREE, TREE / "tests")}
    return {"schema": "rattle.differ-selection.v1", "programs": programs}


def write_new(path, data):
    with path.open("xb") as file:
        file.write(canonical(data))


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
    if not same_output(root.removeprefix("tests/"), mac, x86):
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


def compare(roots, out, *, expect=None, record=None, want=None, source_tree=False):
    selected = inventory(roots, source_tree=source_tree)
    selection = canonical(selected)
    if expect is not None and expect.read_bytes() != selection:
        raise ValueError("test selection differs from the reviewed inventory")
    selection_hash = sha256(selection).hexdigest()
    if record is not None and record.exists():
        raise FileExistsError(record)
    for folder in ("mac", "x86", "results"):
        (out / folder).mkdir()

    def one(pair):
        name, root = pair
        failure = compile_pair(root, name, out)
        if failure:
            return failure, None, None
        ready = (TREE / SIGNALS).parents[1].joinpath("output").read_bytes() if root == SIGNALS else None
        return None, run([out / "mac" / name], ready), ready

    names = {f"t{i}": root for i, root in enumerate(selected["programs"])}
    cases, mac, rows = {}, {}, {}
    with ThreadPoolExecutor(int(os.environ.get("RATTLE_JOBS", "8"))) as pool:
        for name, (failure, result, ready) in zip(names, pool.map(one, names.items())):
            if failure:
                print(f"skip  {names[name]}: {failure}")
                rows[names[name]] = {"status": "skipped"}
                continue
            cases[name] = {"root": names[name], "selection_sha256": selection_hash,
                           "program_sha256": digest(out / "x86" / name),
                           "ready": ready.decode() if ready is not None else None}
            mac[name] = result
    if cases:
        linux(out, cases)
    if {p.name for p in (out / "results").glob("*.json")} != {f"{name}.json" for name in cases}:
        raise ValueError("guest results do not match the requested cases")
    different = 0
    for name, request in cases.items():
        x86 = read(out / "results", name, request)
        same = agree(names[name], mac[name], x86)
        if record is not None:
            rows[names[name]] = {
                "status": "same" if same else "different",
                "mac": dict(summary(mac[name]), program_sha256=digest(out / "mac" / name)),
                "x86": dict(summary(x86), program_sha256=request["program_sha256"]),
            }
        if not same:
            different += 1
            print(f"DIFF  {name} {names[name]}: mac {describe(mac[name])} x86 {describe(x86)}")
    final = discover(want) if want is not None else selected["programs"]
    if inventory(final, source_tree=source_tree) != selected:
        raise ValueError("test selection changed during comparison")
    if record is not None:
        write_new(record, {"schema": "rattle.differ.v2" if source_tree else "rattle.differ.v1",
                           "selection_sha256": selection_hash,
                           "matched_expectation": expect is not None,
                           "selection": selected, "results": rows})
    if not cases:
        sys.exit(f"all {len(names)} programs skipped")
    skipped = len(names) - len(cases)
    print(f"{len(cases) - different} same, {different} differ, {skipped} skipped (Linux/amd64 via Docker)")
    return int(bool(different or skipped))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("substring", nargs="?", default="")
    parser.add_argument("--inventory", type=Path, help="write a new selection file without running programs")
    parser.add_argument("--expect", type=Path, help="require the exact reviewed selection before compiling")
    parser.add_argument("--record", type=Path, help="write a new per-program comparison report")
    parser.add_argument("--source-tree", action="store_true", help="include source directory hashes in the selection")
    args = parser.parse_args()
    selected = sorted(discover(args.substring))
    if args.inventory is not None:
        if args.expect is not None or args.record is not None:
            parser.error("--inventory cannot be combined with --expect or --record")
        write_new(args.inventory, inventory(selected, source_tree=args.source_tree))
        return 0
    with tempfile.TemporaryDirectory(prefix="differ-", dir=P / "build") as folder:
        return compare(selected, Path(folder), expect=args.expect, record=args.record, want=args.substring,
                       source_tree=args.source_tree)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"differ: {error}")
