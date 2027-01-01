#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alternate two installed check drivers against the same 74 files."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

from network_workload import sources, N


def measure(kit, rounds, root):
    drivers = ("before", "dev-check")
    envs = {}
    for driver in drivers:
        cache = root / driver
        cache.mkdir(mode=0o700)
        envs[driver] = dict(os.environ, RATTLE_DEV_CACHE=str(cache))
    samples = {case: {d: [] for d in drivers} for case in ("edit", "unchanged")}
    for n in range(rounds + 1):
        files = sources("rattle", "fee", ["fee"] * N, n + 2, (14, 1))
        for path, text in files.items():
            if not n or path == "tariff.rt":
                (root / path).write_text(text)
        for case in samples:
            for driver in drivers[::1 if n % 2 else -1]:
                record = root / driver / "check"
                prior = record.stat() if record.exists() else None
                start = time.perf_counter_ns()
                result = subprocess.run([kit / driver, "check", "main.rt"], cwd=root, env=envs[driver],
                                        check=True, capture_output=True, timeout=60)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                hit = prior is not None and os.path.samestat(prior, record.stat())
                if hit != (case == "unchanged") or result.stdout or result.stderr:
                    raise ValueError((case, driver, hit, result.stdout, result.stderr))
                if n:
                    samples[case][driver].append(elapsed)
    for case, pair in samples.items():
        ratio = median(pair["dev-check"]) / median(pair["before"])
        print(json.dumps(dict(case=case, ms=pair, ratio=ratio)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--rounds", type=int, default=41)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive rounds required")
    with tempfile.TemporaryDirectory() as work:
        measure(args.kit.resolve(), args.rounds, Path(work))
