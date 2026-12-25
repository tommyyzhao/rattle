#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""edges.py: builds edges/main.rs with rustc and with compile.sh, runs each of its cases with both, and compares what they
print and whether they panic. It needs rustc, and build/rattle-a64."""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__)); CASES = 3 + 12 * 8
with tempfile.TemporaryDirectory() as to:
    subprocess.run(["rustc", "--edition", "2024", "-O", "-C", "overflow-checks=on", "-o", f"{to}/rust", f"{here}/edges/main.rs"], check=True)
    subprocess.run([f"{here}/compile.sh", f"{here}/edges/main.rs", f"{to}/rattle"], check=True, stderr=subprocess.DEVNULL)
    def run(name, case):
        r = subprocess.run([f"{to}/{name}", str(case)], capture_output=True, timeout=60)
        return r.returncode == 0, r.stdout
    def one(case): return run("rust", case), run("rattle", case)
    with ThreadPoolExecutor(4) as pool: results = list(pool.map(one, range(CASES)))
bad = [case for case, (a, b) in enumerate(results) if a != b]
for case in bad[:5]:
    a, b = results[case]; x, y = a[1].splitlines(), b[1].splitlines()
    at = next((i for i in range(min(len(x), len(y))) if x[i] != y[i]), min(len(x), len(y)))
    print(f"case {case}: ends well {a[0]} {b[0]}, line {at}:\n  rustc  {x[at:at+1]}\n  rattle {y[at:at+1]}"[:900])
print(f"{CASES - len(bad)} cases agree, {len(bad)} differ; {sum(not a[0] for a, _ in results)} panic")
sys.exit(bool(bad))
