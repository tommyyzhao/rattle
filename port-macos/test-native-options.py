#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run declared multi-crate fixtures against a warm native.py output directory."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


here = Path(__file__).resolve().parent
tests = here.parent / "rattle/tests"


def exercise(out, flags):
    def check(name, folder, options, *, dependencies=(), expected=None, warm=False, reject=None):
        source = folder / "src"
        root, = source.glob("main.r[st]")
        args = [sys.executable, here / "native.py", out, name, *flags, *options]
        needs = ["core", "std"]
        for dep in dependencies:
            args.extend(["--extra", f"{dep}={folder / dep}/src/lib.rs,core,std,alloc"])
            needs.append(dep)
        args.extend(["--extra", f"{name}={root},{','.join(needs)}"])
        if reject:
            previous = (out / name).read_bytes()
        build = subprocess.run(args, capture_output=True, timeout=120)
        if reject:
            if build.returncode != 1 or reject not in build.stdout or (out / name).read_bytes() != previous:
                raise ValueError(f"{name}: expected rejection without replacing the prior executable: {build!r}")
            return
        if build.returncode:
            raise ValueError(f"{name}: {build.stdout[-1500:]!r} {build.stderr[-500:]!r}")
        if warm and b", 0 steps," not in build.stdout:
            raise ValueError(f"{name}: unchanged options rebuilt steps: {build.stdout!r}")
        if expected is None:
            expected = (folder / "expected.txt").read_bytes()
        run = subprocess.run([out / name], capture_output=True, timeout=15)
        if run.returncode or run.stderr or run.stdout != expected:
            raise ValueError(f"{name} {options}: status {run.returncode}, "
                             f"stdout {run.stdout[:500]!r}, stderr {run.stderr[:500]!r}")

    conditions = tests / "dialect/conditions"
    loud = ["--feature", "conditions/loud"]
    quiet = ["--feature", "conditions/quiet"]
    # The dependency sees loud only when requested. The quiet feature activates
    # a deliberately missing derive in shapes/mod.rs, which must fail the build.
    check("conditions", conditions, loud, dependencies=["gauges"])
    both = (conditions / "expected.txt").read_bytes().replace(b"true false", b"true true")
    check("conditions", conditions, loud + ["--feature", "gauges/loud"], dependencies=["gauges"], expected=both)
    check("conditions", conditions, loud + quiet, dependencies=["gauges"], reject=b"nothing named `Missing`")
    check("conditions", conditions, loud, dependencies=["gauges"])
    check("conditions", conditions, loud, dependencies=["gauges"], warm=True)
    # Keep the module outside src so its contents are visible only via the link.
    with tempfile.TemporaryDirectory() as folder:
        copy = shutil.copytree(conditions, Path(folder) / "conditions")
        shapes = copy / "src/shapes"
        shared = shapes.rename(copy / "shared")
        shapes.symlink_to("../shared", target_is_directory=True)
        check("conditions", copy, loud, dependencies=["gauges"])
        module = shared / "mod.rs"
        module.write_text(module.read_text().replace("COUNT: u8 = 4;", "COUNT: u8 = 9;"))
        original = (copy / "expected.txt").read_bytes()
        changed = original.replace(b"Pair(5) 4", b"Pair(5) 9")
        if changed == original:
            raise ValueError("conditions fixture no longer prints the module constant")
        check("conditions", copy, loud, dependencies=["gauges"], expected=changed)
        check("conditions", copy, loud, dependencies=["gauges"], expected=changed, warm=True)
    check("assertions", conditions / "assertions", ["--no-debug-assertions", "released"],
          dependencies=["released"])
    check("late_temporaries", tests / "dialect/late_temporaries", ["--edition", "late_temporaries/2021"])
    variables = tests / "language/macros/variables"
    env = ["--env", "variables/EMPTY=", "--env", 'variables/GREETING=a "b" = c']
    check("variables", variables, env)
    changed = (variables / "expected.txt").read_bytes().replace(b'a "b" = c', b"next/value")
    check("variables", variables, [*env[:-1], "variables/GREETING=next/value"], expected=changed)
    check("variables", variables, env)
    # The last assignment wins, including when only the order has changed.
    other = ["--env", "variables/GREETING=next/value"]
    check("variables", variables, env + other, expected=changed)
    check("variables", variables, env[:2] + other + env[2:])
    print(f"{flags or ['--baseline']}: linked modules, features, debug assertions, edition and env passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-options-") as folder:
        for flags in ([], ["-O3"]):
            exercise(Path(folder), flags)
