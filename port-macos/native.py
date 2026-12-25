#!/usr/bin/env python3
"""native.py FOLDER MAIN [--image LIBRARY] [--extra NAME=ROOT,DEPENDENCY...] [-O3 [--proved]]: builds the crate MAIN of
seed/crates.txt, or one given with --extra, with build/rattle-a64's own generator, as upstream's
rattle/bootstrap/steps.sh does: an interface and an object for each crate, then a link. With --image, the program
calls the functions of that library, which macOS's loader finds where its header says. The executable is
FOLDER/MAIN. RATTLE names another compiler than build/rattle-a64, TARGET another target than aarch64-macos, and TREE other
sources than build/arm64/rattle. A crate waits only for the interfaces of those
that it depends on.

Objects are built with --baseline, from source, unless -O3 is given: then each crate's bodies are optimized with
those of all the crates below it, and the code is that of `rattle build -O3`, which has no proof. --proved takes the
proved generator's, which is several times as large and slow."""
import os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__))
compiler, tree = os.path.realpath(os.environ.get("RATTLE", f"{here}/build/rattle-a64")), os.path.realpath(os.environ.get("TREE", f"{here}/build/arm64/rattle"))
target = ["--target", os.environ.get("TARGET", "aarch64-macos")]
arguments = sys.argv[1:]
image = extra = None; optimized = "-O3" in arguments
if optimized: arguments.remove("-O3")
generator = ["--unproved"]
if "--proved" in arguments: arguments.remove("--proved"); generator = []
if "--image" in arguments:
    at = arguments.index("--image"); image = os.path.realpath(arguments[at + 1]); del arguments[at:at + 2]
crates = {line.split()[0]: line.split()[1:] for line in open(f"{here}/seed/crates.txt")}
while "--extra" in arguments:
    at = arguments.index("--extra"); name, rest = arguments[at + 1].split("=", 1); del arguments[at:at + 2]
    root, *needs = rest.split(","); crates[name] = [os.path.realpath(root), *needs]
out, main = os.path.realpath(arguments[0]), arguments[1]
os.makedirs(out, exist_ok=True)

def closure(name, seen):
    for d in crates[name][1:]:
        if d not in seen: closure(d, seen)
    if name not in seen: seen.append(name)
    return seen
order = closure(main, [])
failed, done = [], {}

def run(name, step, *options):
    result = subprocess.run([compiler, step, "--library-crates", "core,os,access,heap,global,alloc,std",
        "--crate-name", name, "--output", f"{out}/{name}.{step}", *target, *options], cwd=tree, capture_output=True, text=True)
    if result.returncode or result.stderr.strip():
        print(f"{name} {step}: exit {result.returncode}\n{result.stderr[-2000:]}", flush=True)
    if result.returncode: failed.append((name, step))

def interfaces(name):
    return [w for d in crates[name][1:] for w in ("--interface", f"{out}/{d}.interface", "--codegen-interface", f"{out}/{d}.codegen-interface")]

# One `interface` step can write both interfaces. An older seed doesn't know the option, and takes a step for each.
usage = subprocess.run([compiler, "--help"], capture_output=True, text=True)
writes_both = "--codegen-output" in usage.stdout + usage.stderr

def after(name, steps):
    for d in crates[name][1:]:
        for f in done[d]: f.result()
    if failed: return
    for step in steps:
        both = f"{out}/{name}.rtc" if step == "interface" and writes_both else None  # it takes no other ending
        run(name, step, *interfaces(name), *(["--baseline"] if step == "object" else []), *(["--codegen-output", both] if both else []), crates[name][0])
        if both and os.path.exists(both): os.replace(both, f"{out}/{name}.codegen-interface")

started = time.time()
with ThreadPoolExecutor(os.cpu_count()) as pool:
    objects = []
    for name in order:
        done[name] = [pool.submit(after, name, [step]) for step in ("interface", *([] if writes_both else ["codegen-interface"]))]
        objects.append(pool.submit(after, name, ["bodies" if optimized else "object"]))
    for f in objects: f.result()
if optimized and not failed:
    def optimize(index):
        name = order[index]
        threads = ["--threads", str(os.cpu_count())] if name == main else []
        run(name, "object", "-O3", *generator, *threads, f"{out}/{name}.bodies", *[f"{out}/{d}.bodies" for d in order[:index] if d in closure(name, [])])
    # The largest first, so that none is left to run alone at the end.
    by_size = sorted(range(len(order)), key=lambda index: (order[index] != main, -os.path.getsize(f"{out}/{order[index]}.bodies")))
    with ThreadPoolExecutor(os.cpu_count()) as pool: list(pool.map(optimize, by_size))
if failed: sys.exit(f"{len(failed)} steps failed")
run(main, "link", "--unproved", *(["--image", image] if image else []), *[f"{out}/{n}.object" for n in order])
if failed: sys.exit("the link failed")
os.replace(f"{out}/{main}.link", f"{out}/{main}"); os.chmod(f"{out}/{main}", 0o755)
print(f"{len(order)} crates, {time.time() - started:.1f} s", flush=True)
