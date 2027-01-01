#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh project feedback and dependency replacement on Linux ARM64."""
import argparse
import json
import os
from pathlib import Path
import runpy
from statistics import median
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
APPS = {"words": "bench-words.py", "invoice": "invoice_workload.py", "fanout": "fanout_workload.py"}


def project(root, kit, lang, mode, app, n, homes, atomic):
    home = homes / lang
    home.mkdir(exist_ok=True)
    work = root / lang
    work.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), BLOOD_OFFLINE="1", XDG_CACHE_HOME=str(home / ".cache"),
               XDG_DATA_HOME=str(home / ".local/share"), XDG_CONFIG_HOME=str(home / ".config"))
    cwd = work / "sample"
    if lang == "blood":
        subprocess.run(["blood", "new", "sample"], cwd=work, env=env, capture_output=True,
                       timeout=30, check=True)
        cmd = ["blood", mode]
    else:
        cwd.mkdir()
        cache = work / "private"
        cache.mkdir(mode=0o700)
        env["RATTLE_DEV_CACHE"] = str(cache)
        cmd = [kit / ("dev-check" if mode == "check" else "dev.sh"), mode, "main.rt"]

    _, name, caller, _, data, _ = next(app["edits"](n))
    rate = 2 + n % 6
    before, after = [app["sources"](lang, name, caller, r, data) for r in (rate, rate + 1)]
    leaf, = [key for key in before if before[key] != after[key]]
    path = cwd / leaf
    for key, text in before.items():
        (cwd / key).write_text(text)
    stamp = path.stat()
    replacement = after[leaf].encode()
    invalid = app["sources"](lang, name, caller, "q", data)[leaf].encode()
    original, updated = [f"{app['oracle'](data, r)}\n".encode() for r in (rate, rate + 1)]
    if original == updated or {len(invalid), len(replacement)} != {stamp.st_size}:
        raise ValueError("need distinct answers and equal-size edits")

    steps = ("first", "repeat", "delete", "invalid", "restore", "repeat-restored")
    if atomic:
        steps = ("first", "replace", "rollback", "invalid", "restore", "repeat-restored")
    for case in steps:
        start = time.perf_counter_ns()
        if atomic and case in ("replace", "rollback", "invalid", "restore"):
            tmp = path.with_suffix(".tmp")
            content = {"invalid": invalid, "rollback": before[leaf].encode()}.get(case, replacement)
            tmp.write_bytes(content)
            os.utime(tmp, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            tmp.replace(path)
        elif case == "delete":
            path.unlink()
        elif case in ("invalid", "restore"):
            path.write_bytes(invalid if case == "invalid" else replacement)
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=90)
        ms = (time.perf_counter_ns() - start) / 1e6
        if case in ("replace", "rollback", "invalid", "restore") and path.stat().st_mtime_ns != stamp.st_mtime_ns:
            raise ValueError("timestamp not restored")
        if case in ("delete", "invalid"):
            diagnostic = proc.stdout + proc.stderr
            if not n and mode == "check":
                print(lang, case, diagnostic[:280], file=sys.stderr, flush=True)
            if lang == "blood":
                needle = b"unbound_name: " + (path.stem.encode() if case == "delete" else b"q ")
            else:
                needle = path.name.encode() if case == "delete" else b"nothing named `q`"
            valid = proc.returncode == 1 and needle in diagnostic
        else:
            expected = original if case in ("first", "repeat", "rollback") else updated
            valid = proc.returncode == 0 and (mode == "check" or proc.stdout == expected)
        if not valid:
            raise ValueError((lang, mode, case, proc.returncode, proc.stdout[-300:], proc.stderr[-600:]))
        yield case, ms


def measure(kit, workload, mode, rounds, homes=None, atomic=False):
    app = runpy.run_path(str(HERE / APPS[workload]))
    samples = {}
    for n in range(rounds + 1):
        with tempfile.TemporaryDirectory() as directory:
            # Each step alternates languages. Both generators must finish.
            order = ("blood", "rattle") if n % 2 else ("rattle", "blood")
            streams = [project(Path(directory), kit, lang, mode, app, n, homes or Path(directory), atomic) for lang in order]
            for first, second in zip(*streams, strict=True):
                if first[0] != second[0]:
                    raise ValueError("different project steps")
                if n:
                    for lang, (case, ms) in zip(order, (first, second)):
                        samples.setdefault(case, {}).setdefault(lang, []).append(ms)
    passed = True
    for case, pair in samples.items():
        ratio = median(pair["rattle"]) / median(pair["blood"])
        passed &= ratio <= 1.10
        print(json.dumps(dict(workload=workload, mode=mode, case=case, ms=pair, atomic=atomic, shared_home=homes is not None,
                              ratio=ratio, within_10_percent=ratio <= 1.10)), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--shared-home", action="store_true",
                        help="keep user caches across rounds, with fresh project directories")
    parser.add_argument("--atomic", action="store_true",
                        help="replace a module by rename, undo, break and repair it")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive rounds required")
    passed = True
    for workload in APPS:
        for mode in ("check", "run"):
            with tempfile.TemporaryDirectory() as directory:
                homes = Path(directory) if args.shared_home else None
                passed &= measure(args.kit.resolve(), workload, mode, args.rounds, homes, args.atomic)
    if args.gate and not passed:
        raise SystemExit("project latency target missed")
