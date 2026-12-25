#!/usr/bin/env python3
"""Compiles the compiler's own source to MIR with a native compiler: self.py COMPILER FOLDER [SOURCES]

SOURCES is another tree than this repository's `rattle`, such as the arm64 compiler's, which
`rattle/compiler/backend/arm64/layer.py` lays out.

It does what `compile .. bodies` in rattle/bootstrap/steps.sh does. A crate waits only for the interfaces
of those that it depends on."""
import os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__))
compiler, out = (os.path.realpath(p) for p in sys.argv[1:3])
os.makedirs(out, exist_ok=True)
if len(sys.argv) > 3: tree = os.path.realpath(sys.argv[3])
else:
    tree = f"{here}/build/tree"  # Rattle's folders beside the sources that its build generates.
    os.makedirs(tree, exist_ok=True)
    for name, target in [("compiler", "rattle/compiler"), ("library", "rattle/library"), ("logic", "rattle/logic"), ("tests", "rattle/tests"), ("../antt", "antt"), ("build", "port-macos/seed/generated/build")]:
        if not os.path.islink(f"{tree}/{name}"): os.symlink(f"{here}/../{target}", f"{tree}/{name}")
crates = [line.split() for line in open(f"{here}/seed/crates.txt")]
started, failed, interfaces, steps = time.time(), [], {}, []

def step(name, root, needs, kind):
    options = [o for d in needs for o in ("--interface", f"{out}/{d}.interface", "--codegen-interface", f"{out}/{d}.codegen-interface")]
    run = subprocess.run([compiler, kind, "--library-crates", "core,os,access,heap,global,alloc,std", "--crate-name", name,
        "--output", f"{out}/{name}.{kind}", *options, root], cwd=tree, capture_output=True, text=True)
    if run.returncode or run.stderr: print(f"{name} {kind}: exit {run.returncode}\n{run.stderr[-1500:]}", flush=True)
    if run.returncode: failed.append((name, kind))

def after(needs, *args):
    for d in needs:
        for f in interfaces[d]: f.result()
    if failed: return
    try: step(*args)
    except OSError as error: failed.append((args[0], args[-1])); print(f"{args[0]} {args[-1]}: {error}", flush=True); raise

with ThreadPoolExecutor(os.cpu_count()) as pool:
    for name, root, *needs in crates:
        interfaces[name] = [pool.submit(after, needs, name, root, needs, k) for k in ("interface", "codegen-interface")]
        steps.append(pool.submit(after, needs, name, root, needs, "bodies"))
print(f"{len(crates)} crates, {len(failed)} steps failed, {time.time() - started:.1f} s")
sys.exit(bool(failed))
