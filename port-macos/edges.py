#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""edges.py: builds each program of edges/ with rustc and with compile.sh, runs each of its cases with both, and compares
what they print and whether they panic. It needs rustc, and build/rattle-a64."""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__)); CASES = [("main", k) for k in range(3 + 12 * 8)] + [("searches", k) for k in range(8 * 3)]
with tempfile.TemporaryDirectory() as to, ThreadPoolExecutor(4) as pool:
    def build(name):
        subprocess.run(["rustc", "--edition", "2024", "-O", "-C", "overflow-checks=on", "-o", f"{to}/{name}-rust", f"{here}/edges/{name}.rs"], check=True)
        subprocess.run([f"{here}/compile.sh", f"{here}/edges/{name}.rs", f"{to}/{name}-rattle"], check=True, stderr=subprocess.DEVNULL)
    list(pool.map(build, ("main", "searches")))
    def run(name, case):
        r = subprocess.run([f"{to}/{name}", str(case)], capture_output=True, timeout=60)
        return r.returncode == 0, r.stdout
    def one(case): return run(f"{case[0]}-rust", case[1]), run(f"{case[0]}-rattle", case[1])
    results = list(pool.map(one, CASES))
bad = [k for k, (a, b) in enumerate(results) if a != b]
for k in bad[:5]:
    a, b = results[k]; x, y = a[1].splitlines(), b[1].splitlines()
    at = next((i for i in range(min(len(x), len(y))) if x[i] != y[i]), min(len(x), len(y)))
    print(f"{CASES[k]}: ends well {a[0]} {b[0]}, line {at}:\n  rustc  {x[at:at+1]}\n  rattle {y[at:at+1]}"[:900])
print(f"{len(CASES) - len(bad)} cases agree, {len(bad)} differ; {sum(not a[0] for a, _ in results)} panic")
sys.exit(bool(bad))
