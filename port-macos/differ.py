#!/usr/bin/env python3
"""Compiles test programs natively and for x86-64 Linux, runs both, and compares their output and exit codes.

differ.py [TEST_ROOT_SUBSTRING]   Only programs that need no crate but the standard library's."""
import glob, os, re, subprocess, sys, shutil
from concurrent.futures import ThreadPoolExecutor
sys.stdout.reconfigure(line_buffering=True)
P = os.path.dirname(os.path.realpath(__file__)); tree = f"{P}/build/tree"; out = f"{P}/build/differ"
shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/x86"); os.makedirs(out + "/mac")
want = sys.argv[1] if len(sys.argv) > 1 else ""
L = "core,os,access,heap,global,alloc,std"
lib = {"core": "", "os": ",core", "access": ",core,os", "heap": ",core,access,os", "global": ",core", "alloc": ",core,global", "std": ",core,access,alloc,global,heap,os"}
roots = []
for pattern in ("library", "language", "programs", "dialect", "panic", "main", "first_programs", "random", "unproved"):
    for f in glob.glob(f"{P}/../rattle/tests/{pattern}/**/*.r[ts]", recursive=True):
        f = os.path.relpath(f, f"{P}/../rattle"); text = open(f"{tree}/{f}", errors="replace").read()
        if want in f and re.search(r"^(pub )?(total )?fn main\(\)", text, re.M): roots.append(f)
roots.sort()
def run(args, **k):
    try: return subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, **k)
    except subprocess.TimeoutExpired: return None
def one(i):
    f = roots[i]; name = "t%d" % i
    b = run([f"{P}/dist/bin/rattlec", f, "--name", name, "-o", f"{out}/mac/{name}"], cwd=tree)
    if b.returncode: return "no", b.stderr.decode(errors="replace")[:300]
    x = run([f"{P}/build/rattle", "build", "--unproved", "--crate-name", name, "--output", f"{out}/x86/{name}", "--library-crates", L, "--threads", "2",
        *[f"{c}=library/{c}/src/lib.rt{d}" for c, d in lib.items()], f"{name}={f},core,std"], cwd=tree)
    if x.returncode: return "no", "x86: " + x.stderr.decode(errors="replace")[:300]
    os.makedirs(f"{out}/cwd/{name}")
    r = run([f"{out}/mac/{name}"], timeout=60, cwd=f"{out}/cwd/{name}")
    return "ran", (None if r is None else (r.returncode % 256 if r.returncode >= 0 else 128 - r.returncode, r.stdout, r.stderr), b.stderr.decode())
with ThreadPoolExecutor(8) as pool: mac = list(pool.map(one, range(len(roots))))
script = 'cd /o; mkdir -p /tmp/w; for p in x86/*; do n=${p#x86/}; mkdir /tmp/w/$n; (cd /tmp/w/$n; timeout 60 /o/$p < /dev/null > /o/r/$n.out 2> /o/r/$n.err; echo $? > /o/r/$n.code); done 2>/dev/null'
os.makedirs(out + "/r")
subprocess.run(["docker", "run", "--rm", "--network", "none", "--platform", "linux/amd64", "-v", f"{out}:/o", "rattle-builder-amd64", "bash", "-c", script])
same = differ = skipped = 0
for i, f in enumerate(roots):
    kind, result = mac[i]
    if kind == "no": skipped += 1; print(f"skip  {f}: {result.strip().splitlines()[0] if result.strip() else ''}"); continue
    r, notes = result; n = f"{out}/r/t{i}"
    x = (int(open(n + ".code").read()), open(n + ".out", "rb").read(), open(n + ".err", "rb").read())
    if r and r[0] == x[0] and r[1] == x[1]: same += 1
    else: differ += 1; print(f"DIFF  t{i} {f}: mac {r and (r[0], r[1][-150:], r[2][-200:])} x86 {(x[0], x[1][-150:], x[2][-200:])} {notes.strip()[:300]}")
print(f"{same} same, {differ} differ, {skipped} skipped")
