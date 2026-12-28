#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""edges.py: builds each program of edges/ with rustc and with compile.sh, runs each of its cases with both, and compares
what they print, and where and why they panic. Arguments name programs, or else all are run. It needs rustc, and
build/rattle-a64."""
import glob, itertools, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__)); COUNTS = {"signs": 120, "guards": 9 * 60, "adapters": 20 * 12, "divides": 7 * 40, "rounds": 11 * 8, "found": 10 * 8, "ways": 4 * 43 * 8, "main": 3 + 12 * 8, "searches": 8 * 3, "checks": 8 * 15 * 12, "blocks": 8 * 32 * 14, "pages": 6 * 11, "held": 17 * 120, "floats": 240, "finds": 480, "lanes": 240, "states": 360, "ranges": 26 * 150, "nests": 43 * 150, "narrows": 1600, "falls": 7 * 24 * 10, "rows": (7 * 52 + 2 * 20 + 30 + 24) * 6, "quotients": 23, "sums": 23 * 160, "dots": 5 * 22 + 6, "slots": 11 * 7, "descent": sum(range(2, 15))}
COUNTS["equality"] = 8
disk_programs = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(f"{here}/edges/*.rs")}
unlisted = sorted(disk_programs - set(COUNTS))
missing_files = sorted(set(COUNTS) - disk_programs)
if unlisted or missing_files:
    sys.exit(f"edges manifest mismatch: unlisted={unlisted} missing={missing_files}")
unknown = sorted(set(sys.argv[1:]) - set(COUNTS))
if unknown:
    sys.exit(f"unknown edge programs: {unknown}")
COUNTS = {name: count for name, count in COUNTS.items() if not sys.argv[1:] or name in sys.argv[1:]}
if not COUNTS: sys.exit("no matching edge programs")
CASES = ((name, k) for name, count in COUNTS.items() for k in range(count))
# What pages.rs reads. It is there before the program starts, as Rattle's programs call no function of C.
PAGES = """#include <sys/mman.h>
#include <stdlib.h>
__attribute__((constructor)) static void start(void) {
  if (mmap((void *)0x700000000, 65536, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE | MAP_FIXED, -1, 0) == MAP_FAILED) abort();
  if (mmap((void *)0x700010000, 65536, PROT_NONE, MAP_ANON | MAP_PRIVATE | MAP_FIXED, -1, 0) == MAP_FAILED) abort();
  for (long k = 0; k < 8; k++) if (mmap((void *)(0x700020000 + k * 16384), 16384, k % 2 ? PROT_NONE : PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE | MAP_FIXED, -1, 0) == MAP_FAILED) abort();
}"""
with tempfile.TemporaryDirectory() as to, ThreadPoolExecutor(4) as pool:
    def build(name):
        subprocess.run(["rustc", "--edition", "2024", "-O", "-C", "overflow-checks=on", "-o", f"{to}/{name}-rust", f"{here}/edges/{name}.rs"], check=True)
        r = subprocess.run([f"{here}/compile.sh", f"{here}/edges/{name}.rs", f"{to}/{name}-rattle"], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"compile.sh failed for {name} (exit {r.returncode}):\n{r.stderr[-2000:]}")
    list(pool.map(build, COUNTS))
    subprocess.run(["clang", "-dynamiclib", "-x", "c", "-", "-o", f"{to}/pages.dylib"], input=PAGES.encode(), check=True)
    def run(name, case):
        r = subprocess.run([f"{to}/{name}", str(case)], capture_output=True, timeout=60,
            env={**os.environ, **({"DYLD_INSERT_LIBRARIES": f"{to}/pages.dylib"} if name.startswith("pages") else {})})
        # Both say where they panicked, and why. Rattle names another column where a `Vec` in a `Vec` is indexed.
        ends = 2 if name.startswith("guards") else 3
        return r.returncode == 0, r.stdout + b"\n".join(b":".join(m[1].split(b":")[:ends]) + b" " + m[2] for m in re.finditer(rb"panicked at .*?(:\d+:\d+):\n(.*)", r.stderr))
    def one(case): return run(f"{case[0]}-rust", case[1]), run(f"{case[0]}-rattle", case[1])
    # Executor.map eagerly queues the iterable on older Python versions.
    # Keep a small batch and only the first five diagnostics.
    bad, panics = 0, 0
    while batch := list(itertools.islice(CASES, 64)):
        for case, (a, b) in zip(batch, pool.map(one, batch)):
            panics += not a[0]
            if a == b: continue
            bad += 1
            if bad > 5: continue
            x, y = a[1].splitlines(), b[1].splitlines()
            at = next((i for i in range(min(len(x), len(y))) if x[i] != y[i]), min(len(x), len(y)))
            print(f"{case}: ends well {a[0]} {b[0]}, line {at}:\n  rustc  {x[at:at+1]}\n  rattle {y[at:at+1]}"[:900])
print(f"{sum(COUNTS.values()) - bad} cases agree, {bad} differ; {panics} panic")
sys.exit(bool(bad))
