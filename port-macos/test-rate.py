#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare two native Rattle generators with Rust and an unbounded integer oracle."""
import hashlib
import itertools
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
RATE = HERE / "examples/rate"
MAX = (1 << 64) - 1
SCALE = 1_000_000


def words():
    # SplitMix64, with wrapping only in this input generator.
    state = 200200
    while True:
        state = (state + 0x9E3779B97F4A7C15) & MAX
        x = ((state ^ (state >> 30)) * 0xBF58476D1CE4E5B9) & MAX
        x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & MAX
        yield x ^ (x >> 31)


def cases():
    q = MAX // SCALE
    edges = [0, 1, 2, SCALE - 1, SCALE, SCALE + 1, 2**32 - 1, 2**32,
             q - 1, q, q + 1, 2**63 - 1, 2**63, MAX - 1, MAX]
    yield from itertools.product(edges, repeat=3)
    # Wrapping multiplication would accept the first and reject the second.
    yield q + 1, 1, (q + 1) * SCALE - (MAX + 1)
    yield 1, q + 1, SCALE
    stream = words()
    for i in range(120_000):
        n, d, limit = next(stream), next(stream), next(stream)
        yield n, d, limit if i % 4 == 0 else limit % (SCALE + 1)
    for _ in range(20_000):
        d, limit = next(stream), next(stream) % (SCALE + 1)
        bound = d * limit // SCALE
        for n in (max(0, bound - 1), bound, min(MAX, bound + 1)):
            yield n, d, limit


def check(folder):
    data = bytearray()
    expected = bytearray()
    for n, d, limit in cases():
        data.extend(f"{n} {d} {limit}\n".encode("ascii"))
        expected.append(2 if d == 0 or limit > SCALE else int(n * SCALE <= d * limit))
    digest = hashlib.sha256(expected).hexdigest()
    if len(expected) != 183377 or digest != "22ae3f316c6cac0af18f149ceccc9808eeb3eb9172bdf6ae681341c57f56c554":
        raise ValueError("unexpected reference corpus")
    for name, args in [
        ("rust", ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes", RATE / "reference.rs", "-o"]),
        ("baseline", [HERE / "compile.sh", "--proved", RATE / "guard.rt"]),
        ("optimized", [HERE / "compile.sh", RATE / "guard.rt"]),
    ]:
        binary = folder / name
        subprocess.run([*args, binary], check=True, timeout=180)
        actual = subprocess.check_output([binary], input=bytes(data), timeout=60)
        if len(actual) != len(expected):
            raise ValueError(f"{name}: got {len(actual)} bytes, expected {len(expected)}")
        if actual != expected:
            i = next(i for i, b in enumerate(actual) if b != expected[i])
            raise ValueError(f"{name}: {data.splitlines()[i]!r} got {actual[i]}, expected {expected[i]}")
        print(f"{name}: {len(expected)} cases matched, sha256 {digest}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
