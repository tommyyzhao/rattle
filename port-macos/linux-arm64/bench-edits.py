#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alternate matched Blood and Rattle edits. Times include file write and CLI startup."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time


def source(lang, count, change, split=False, group_size=0):
    blood = lang == "blood"
    lines = ["namespace sample\n"] if blood else []
    for i in range(count):
        value = change if i == 0 else "1"
        expr = "false" if value is None else f"x + {value}"
        lines.append(f"fn step{i}(x: u64) -> u64 {{ {expr} }}")
    helper = None
    prefix = ""
    if split:
        # Keep the entry point byte-identical for the entire edit cycle.
        helper = ("namespace steps\n" if blood else "") + "".join(
            "pub " + fn + "\n" for fn in lines if fn.startswith("fn "))
        lines = ["namespace sample\n"] if blood else ["mod steps;"]
        prefix = "steps." if blood else "steps::"
    calls, callee = count, "step"
    if group_size:
        # Both languages execute every step once. Bound lexical depth in
        # main and in each group to stay within Blood's resolver limit.
        for group, first in enumerate(range(0, count, group_size)):
            end = min(first + group_size, count)
            lines.append(f"fn group{group}(v{first}: u64) -> u64 {{")
            for i in range(first, end):
                lines.append(f"let v{i+1} = {prefix}step{i}(v{i})" + ("" if blood else ";"))
            lines.extend([f"v{end}", "}"])
        calls, callee, prefix = (count + group_size - 1) // group_size, "group", ""
    if blood:
        lines.append("pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {")
        lines.append("let v0: u64 = 0")
    else:
        lines.extend(["#[unconfined]", "fn main() {", "let v0: u64 = 0;"])
    for i in range(calls):
        lines.append(f"let v{i+1} = {prefix}{callee}{i}(v{i})" + ("" if blood else ";"))
    lines.append(f'std.sys.Stdio.write_out("$v{calls}\\n")?' if blood else f'println!("{{}}", v{calls});')
    return "\n".join(lines) + "\n}\n", helper


def peak_run(command, cwd, env):
    # Linux wait4 accounts for the largest resident set among the child and
    # descendants it reaped. Run separately so polling never affects timings.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(command, cwd=cwd, env=env, stdout=out, stderr=err) as proc:
            deadline = time.monotonic() + 90
            while True:
                pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
                if pid:
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    break
                if time.monotonic() >= deadline:
                    proc.kill()
                    raise subprocess.TimeoutExpired(command, 90)
                time.sleep(0.005)
            out.seek(0)
            err.seek(0)
            return subprocess.CompletedProcess(command, proc.returncode, out.read(), err.read()), usage.ru_maxrss


def measure(root, dev, mode, count, rounds, split, session=None, rss=False, group_size=0):
    sample = root / "sample"
    subprocess.run(["blood", "new", "sample"], cwd=root, capture_output=True, check=True)
    commands = {"blood": (sample / "main.blood", ["blood", mode]),
                "rattle": (root / "main.rt", [dev, mode, "main.rt"])}
    cache = root / "cache"
    cache.mkdir(mode=0o700)
    env = dict(os.environ, RATTLE_DEV_CACHE=str(cache))
    if split:
        for lang, (path, _) in commands.items():
            path.write_text(source(lang, count, 1, True, group_size)[0])
    samples = {}
    for n in range(rounds + 1):
        for case, change in [("edit", 11 + n * 2), ("unchanged", 11 + n * 2),
                             ("reject", None), ("repair", 12 + n * 2)]:
            for lang in list(commands)[::1 if n % 2 else -1]:
                path, command = commands[lang]
                main, helper = source(lang, count, change, split, group_size)
                code = helper if split else main
                if split:
                    path = path.with_name("steps" + path.suffix)
                start = time.perf_counter_ns()
                if case != "unchanged":
                    path.write_text(code)
                if rss:
                    proc, peak = peak_run(command, path.parent, env)
                elif lang == "rattle" and session is not None:
                    proc = session.check()
                else:
                    proc = subprocess.run(command, cwd=path.parent, env=env, capture_output=True, timeout=90)
                ms = (time.perf_counter_ns() - start) / 1e6
                if change is None:
                    valid = proc.returncode == 1 and b"u64" in proc.stdout + proc.stderr
                else:
                    valid = proc.returncode == 0
                    if mode == "run":
                        valid &= proc.stdout == f"{count - 1 + change}\n".encode()
                if not valid:
                    raise ValueError((lang, mode, case, proc.returncode, proc.stdout[-500:], proc.stderr[-900:]))
                if n:
                    samples.setdefault(case, {}).setdefault(lang, []).append(peak if rss else ms)
    metadata = {"group_size": group_size} if group_size else {}
    passed = True
    for case, pair in samples.items():
        ratio = median(pair["rattle"]) / median(pair["blood"])
        if rss:
            print(json.dumps(dict(mode=mode, driver=dev.name, layout="module" if split else "single",
                                  functions=count, case=case, maxrss_kib=pair, rss_ratio=ratio, **metadata)), flush=True)
            continue
        passed &= ratio <= 1.10
        print(json.dumps(dict(mode=mode, driver="session" if session else dev.name, session=session is not None, layout="module" if split else "single", functions=count, case=case, ms=pair,
                              ratio=ratio, within_10_percent=ratio <= 1.1, **metadata)), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1, 100])
    parser.add_argument("--layout", choices=("single", "module", "both"), default="single")
    check = parser.add_mutually_exclusive_group()
    check.add_argument("--direct-check", action="store_true")
    check.add_argument("--session-compiler", type=Path, help="keep a staged MIR checker open for check cases")
    parser.add_argument("--gate", action="store_true", help="fail if any median exceeds 1.10 times Blood")
    parser.add_argument("--rss", action="store_true", help="report Linux peak KiB separately from latency")
    parser.add_argument("--group-size", type=int, default=0, help="split the call chain into helpers of this size")
    args = parser.parse_args()
    if args.group_size < 0:
        parser.error("group size cannot be negative")
    if args.rss and (sys.platform != "linux" or args.session_compiler or args.gate):
        parser.error("--rss requires Linux fresh processes without a timing gate")
    if min(args.rounds, *args.sizes) < 1:
        parser.error("positive sizes and rounds required")
    passed = True
    for size in args.sizes:
        for mode in ("check", "run"):
            for layout in (("single", "module") if args.layout == "both" else (args.layout,)):
                with tempfile.TemporaryDirectory() as directory:
                    root, kit = Path(directory), args.kit.resolve()
                    context = nullcontext()
                    if mode == "check" and args.session_compiler:
                        from check_session import CheckSession
                        context = CheckSession(args.session_compiler, kit, root)
                    with context as session:
                        passed &= measure(root, kit / ("dev-check" if args.direct_check and mode == "check" else "dev.sh"), mode, size, args.rounds,
                                          layout == "module", session, args.rss, args.group_size)
    if args.gate and not passed:
        raise SystemExit("edit latency target missed; see per-case ratios")
