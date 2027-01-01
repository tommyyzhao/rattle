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
DEFAULTS = {"words": "bench-words.py", "invoice": "invoice_workload.py", "fanout": "fanout_workload.py"}

APPS = {**DEFAULTS, "network": "network_workload.py",
        "pipeline": "pipeline_workload.py", "nesting": "nesting_workload.py"}


def project(root, kit, lang, mode, app, n, homes, atomic, migration, stale_caller):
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
    if migration:
        # Rename the API and its 64 consumers without changing byte counts.
        old_name = name
        name = {"fee": "tax", "cost": "levy"}[name]
        caller = [name] * len(caller)
        after = app["sources"](lang, name, caller, rate + 1, data)
    changed = [key for key in before if before[key] != after[key]]
    if len(changed) != (65 if migration else 1):
        raise ValueError("unexpected number of changed modules")
    stamps = {key: (cwd / key).stat() for key in changed}
    invalid = app["sources"](lang, name, caller, "q", data)[leaf].encode()
    original, updated = [f"{app['oracle'](data, r)}\n".encode() for r in (rate, rate + 1)]
    if original == updated or len(invalid) != stamps[leaf].st_size or any(
            len(after[k].encode()) != stamps[k].st_size for k in changed):
        raise ValueError("need distinct answers and equal-size edits")

    steps = ("first", "repeat", "delete", "invalid", "restore", "repeat-restored")
    if atomic:
        steps = ("first", "replace", "rollback", "invalid", "restore", "repeat-restored")
    if stale_caller:
        consumers = [key for key in changed if key != leaf]
        # Rotate through the branches, including the last caller in round one.
        target = consumers[(-17 * n + 16) % len(consumers)]
        steps += ("stale", "fix-caller", "repeat-fixed")
    for case in steps:
        start = time.perf_counter_ns()
        if atomic and case in ("replace", "rollback", "invalid", "restore", "stale", "fix-caller"):
            # The invalid save installs the complete migration with
            # one bad rate. Only the tariff needs repair afterwards.
            edits = [leaf] if case == "restore" else changed
            if case in ("stale", "fix-caller"):
                edits = [target]
            for key in edits:
                stamp = stamps[key]
                dest = cwd / key
                tmp = dest.with_suffix(".tmp")
                content = (before if case in ("rollback", "stale") else after)[key].encode()
                tmp.write_bytes(invalid if case == "invalid" and key == leaf else content)
                os.utime(tmp, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                tmp.replace(dest)
        elif case == "delete":
            path.unlink()
        elif case in ("invalid", "restore"):
            stamp = stamps[leaf]
            path.write_bytes(invalid if case == "invalid" else after[leaf].encode())
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=90)
        ms = (time.perf_counter_ns() - start) / 1e6
        if case in ("replace", "rollback", "invalid", "restore", "stale", "fix-caller") and any(
                (cwd / key).stat().st_mtime_ns != stamp.st_mtime_ns for key, stamp in stamps.items()):
            raise ValueError("timestamp not restored")
        if case == "stale":
            diagnostic = proc.stdout + proc.stderr
            if not n:
                print(lang, case, diagnostic[:400], file=sys.stderr, flush=True)
            valid = proc.returncode == 1 and old_name.encode() in diagnostic and target.encode() in diagnostic
        elif case in ("delete", "invalid"):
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


def measure(kit, workload, mode, rounds, homes=None, atomic=False, stale_caller=False):
    app = runpy.run_path(str(HERE / APPS[workload]))
    samples = {}
    for n in range(rounds + 1):
        with tempfile.TemporaryDirectory() as directory:
            # Each step alternates languages. Both generators must finish.
            order = ("blood", "rattle") if n % 2 else ("rattle", "blood")
            streams = [project(Path(directory), kit, lang, mode, app, n, homes or Path(directory), atomic,
                               atomic and workload == "network", stale_caller) for lang in order]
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
        print(json.dumps(dict(workload=workload, mode=mode, case=case, ms=pair, atomic=atomic, stale_caller=stale_caller, shared_home=homes is not None,
                              ratio=ratio, within_10_percent=ratio <= 1.10)), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--workload", choices=APPS, help="select one project, including the 74-file network")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--shared-home", action="store_true",
                        help="keep user caches across rounds, with fresh project directories")
    parser.add_argument("--atomic", action="store_true",
                        help="replace a module by rename, undo, break and repair it")
    parser.add_argument("--stale-caller", action="store_true",
                        help="undo and repair just one caller after the network migration")
    args = parser.parse_args()
    if args.stale_caller and (args.workload != "network" or not args.atomic):
        parser.error("--stale-caller requires --atomic --workload network")
    if args.rounds < 1:
        parser.error("positive rounds required")
    passed = True
    for workload in ([args.workload] if args.workload else DEFAULTS):
        for mode in ("check", "run"):
            with tempfile.TemporaryDirectory() as directory:
                homes = Path(directory) if args.shared_home else None
                passed &= measure(args.kit.resolve(), workload, mode, args.rounds, homes, args.atomic, args.stale_caller)
    if args.gate and not passed:
        raise SystemExit("project latency target missed")
