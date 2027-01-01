#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Differential test for the Linux ARM64 developer MIR session."""
import argparse
from pathlib import Path
from check_session import CheckSession, command
import subprocess
import tempfile
import time


def transport(root):
    compiler = root / "fake"
    def program(body):
        compiler.write_text("#!/usr/bin/env python3\nimport sys, time\n" + body)
        compiler.chmod(0o700)

    with CheckSession(compiler, root, root) as session:
        for body, error in [
            ("sys.stdout.write('o'); sys.stdout.flush(); time.sleep(10)", TimeoutError),
            ("sys.exit(1)", RuntimeError),
            ("print('maybe')", RuntimeError),
        ]:
            program(body)
            try:
                session.check(timeout=0.5 if error is TimeoutError else 5)
            except error:
                if session.proc is not None:
                    raise ValueError("failed compiler remained active")
            else:
                raise ValueError("accepted invalid reply")
        program("print('failed', flush=True); sys.stdin.read()")
        if session.check().returncode != 1:
            raise ValueError("lost rejection after restart")
    print("session timeout, EOF, malformed reply and restart passed")


def exercise(compiler, kit, root):
    source = root / "main.rt"
    sibling = root / "steps.rt"
    entry = 'mod steps;\n#[unconfined]\nfn main() { let x: u64 = steps::step(5); println!("{}", x); }\n'
    good = 'pub fn step(x: u64) -> u64 { x + 3 }\n'
    bad = good.replace("x + 3", "false")
    cases = [(entry, good, True), (entry, good, True), (entry, bad, False),
             (entry, good, True), (entry, good.replace("3", "9"), True),
             (entry, good.replace("step", "other"), False),
             (entry.replace("::step", "::other"), good.replace("step", "other"), True),
             (entry, good.replace("x + 3", "x +"), False),
             (entry, good, True), (entry.replace("step(5)", "step(false)"), good, False),
             (entry, good, True)]
    cmd = command(compiler, kit, root / "fresh.mir")
    with CheckSession(compiler, kit, root, max_checks=8) as session:
        for index, (main, steps, expected) in enumerate(cases):
            source.write_text(main)
            sibling.write_text(steps)
            fresh = subprocess.run(cmd, cwd=root, capture_output=True, timeout=60)
            if fresh.returncode != int(not expected):
                raise ValueError((index, fresh.returncode, fresh.stderr[-500:]))
            start = time.perf_counter_ns()
            prior = session.proc
            result = session.check()
            if (session.proc is prior) != (index not in (0, 8)):
                raise ValueError("unexpected session lifetime")
            ms = (time.perf_counter_ns() - start) / 1e6
            if (result.returncode, result.stderr) != (fresh.returncode, fresh.stderr):
                raise ValueError((index, result, fresh))
            print(index, expected, round(ms, 2), flush=True)
    print(f"{len(cases)} session results matched fresh MIR checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        transport(Path(tmp))
        exercise(args.compiler.resolve(), args.kit.resolve(), Path(tmp))
