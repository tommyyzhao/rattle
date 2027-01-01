#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Edit a two-module word statistics program. Check diagnostics and output."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

from check_session import CheckSession

BLOOD = """namespace words

pub fn NAME(text: [u8]) -> u64 {
    let start = 0u64
    let score = 0u64
    for i in 0..text.len() + 1 {
        if i == text.len() || text[i] == ' ' {
            if i > start {
                let width = i - start
                score += width * width + BONUS
            }
            start = i + 1
        }
    }
    score
}
"""
RATTLE = """pub fn NAME(text: &[u8]) -> u64 {
    let mut start = 0usize;
    let mut score = 0u64;
    for i in 0..text.len() + 1 {
        if i == text.len() || text[i] == b' ' {
            if i > start {
                let width = (i - start) as u64;
                score += width * width + BONUS;
            }
            start = i + 1;
        }
    }
    score
}
"""


def sources(lang, name, caller, bonus, data):
    blood = lang == "blood"
    helper = (BLOOD if blood else RATTLE).replace("NAME", name).replace("BONUS", str(bonus))
    if blood:
        main = ('namespace sample\n\npub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {\n'
                f'    let answer = words.{caller}("{data}")\n'
                '    std.sys.Stdio.write_out("$answer\\n")?\n}\n')
        return {"main.blood": main, "words.blood": helper}
    main = ('mod words;\n#[unconfined]\nfn main() {\n'
            f'    let answer = words::{caller}(b"{data}");\n'
            '    println!("{}", answer);\n}\n')
    return {"main.rt": main, "words.rt": helper}


def edits(n):
    name, new = ("weight", "total") if n % 2 == 0 else ("total", "weight")
    data = "  red   fox jumps  " * 17 + "end" * n
    yield "body", name, name, 2*n+1, data, None
    yield "unchanged", name, name, 2*n+1, data, None
    yield "rename", new, name, 2*n+1, data, name
    yield "caller", new, new, 2*n+1, data, None
    yield "type", new, new, "false", data, "u64"
    yield "repair", new, new, 2*n+2, data, None
    yield "input", new, new, 2*n+2, data + "end", None


def oracle(data, bonus):
    return sum(len(w)**2 + bonus for w in data.split())


def measure(root, kit, mode, rounds, compiler, workload="words", direct=False):
    render, sequence, expected_value = sources, edits, oracle
    changes = {"unchanged": 0}
    if workload == "fanout":
        import fanout_workload as fanout
        render, sequence, expected_value = fanout.sources, fanout.edits, fanout.oracle
        changes = fanout.CHANGES
    if workload == "network":
        import network_workload as network
        render, sequence, expected_value = network.sources, network.edits, network.oracle
        changes = network.CHANGES
    if workload == "nesting":
        import nesting_workload as nesting
        render, sequence, expected_value = nesting.sources, nesting.edits, nesting.oracle
    if workload == "pipeline":
        import pipeline_workload as pipeline
        render, sequence, expected_value = pipeline.sources, pipeline.edits, pipeline.oracle
    if workload == "invoice":
        import invoice_workload as invoice
        render, sequence, expected_value = invoice.sources, invoice.edits, invoice.oracle
    sample = root / "sample"
    subprocess.run(["blood", "new", "sample"], cwd=root, check=True, capture_output=True)
    cache = root / "cache"
    cache.mkdir(mode=0o700)
    env = dict(os.environ, RATTLE_DEV_CACHE=str(cache))
    driver = "dev-check" if direct and mode == "check" else "dev.sh"
    commands = {"blood": (sample, ["blood", mode]),
                "rattle": (root, [kit / driver, mode, "main.rt"])}
    previous = {lang: {} for lang in commands}
    samples = {}
    context = CheckSession(compiler, kit, root) if mode == "check" and compiler else nullcontext()
    with context as session:
        for n in range(rounds + 1):
            for case, name, caller, bonus, data, error in sequence(n):
                for lang in list(commands)[::1 if n % 2 else -1]:
                    cwd, cmd = commands[lang]
                    files = render(lang, name, caller, bonus, data)
                    changed = {k: v for k, v in files.items() if previous[lang].get(k) != v}
                    if n and len(changed) != changes.get(case, 1):
                        raise ValueError((lang, case, "unexpected changed files", list(changed)))
                    previous[lang] = files
                    start = time.perf_counter_ns()
                    for path, text in changed.items():
                        (cwd / path).write_text(text)
                    if lang == "rattle" and session:
                        result = session.check()
                    else:
                        result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=90)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if error:
                        valid = result.returncode == 1 and error.encode() in result.stdout + result.stderr
                    else:
                        valid = result.returncode == 0
                        if mode == "run":
                            expected = expected_value(data, bonus)
                            valid &= result.stdout == f"{expected}\n".encode()
                    if not valid:
                        raise ValueError((lang, mode, case, result.returncode, result.stdout[-600:], result.stderr[-900:]))
                    if n:
                        samples.setdefault(case, {}).setdefault(lang, []).append(elapsed)
    passed = True
    for case, pair in samples.items():
        ratio = median(pair["rattle"]) / median(pair["blood"])
        passed &= ratio <= 1.10
        print(json.dumps(dict(workload=workload, mode=mode, driver=driver if not session else "session", session=session is not None, case=case, ms=pair,
                              ratio=ratio, within_10_percent=ratio <= 1.10)), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    check = parser.add_mutually_exclusive_group()
    check.add_argument("--session-compiler", type=Path)
    check.add_argument("--direct-check", action="store_true")
    parser.add_argument("--workload", choices=("words", "invoice", "fanout", "network", "nesting", "pipeline"), default="words")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive round count required")
    passed = True
    for mode in ("check", "run"):
        with tempfile.TemporaryDirectory() as directory:
            passed &= measure(Path(directory), args.kit.resolve(), mode, args.rounds, args.session_compiler, args.workload, args.direct_check)
    if args.gate and not passed:
        raise SystemExit(f"{args.workload} latency target missed")
