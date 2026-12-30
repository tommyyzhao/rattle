#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare two native Rattle generators with Rust and an unbounded integer oracle."""
import hashlib
import itertools
from pathlib import Path
import subprocess
import tempfile

from replay_checks import builds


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


def batches():
    yield b"", 0, b""
    yield b" +0000\t+1\x0c+0\r\n1\r1 0\n0 0 0", 0, b"\1\0\2"
    yield b"1 1 1000001\n+18446744073709551615 18446744073709551615 1000000 ", 0, b"\2\1"
    yield b"0" * 1_000_000 + b"1 1 1000000", 0, b"\1"
    for row in (b"\n", b" \t", b"0 0", b"0 0 0 0", b"-0 1 2", b"+ 1 2",
                b"++1 2 3", b"0 1 2x", b"0\v1 2", b"0 1 2\0", b"0 1 \xc2\xa0",
                b"18446744073709551616 1 0", b"18446744073709551619 0 1"):
        yield b"0 1 0\n" + row, 2, b""
    # Put each possible split of the largest u64 at the read boundary.
    for split in range(21):
        prefix = b" " * (65536 - split)
        yield prefix + b"18446744073709551615 18446744073709551615 1000000\n", 0, b"\1"
        yield prefix + b"18446744073709551616 1 1\n", 2, b""
    yield b"0 1 0\n" + b"9" * 65536 + b"\xff", 1, b""
    # A late failure must suppress even a full buffer of valid decisions.
    yield b"0 1 0\n" * 100_000 + b"x\n", 2, b""
    yield b"x\n\xff", 1, b""
    for offset in (1, 2, 3):
        prefix = b" " * (65536 - offset)
        yield prefix + b"\xf0\x9f\x92\xa1", 2, b""
        yield prefix + b"\xf0\x9f\x92", 1, b""
        yield prefix + b"\xf0\x9f\x92X", 1, b""
        yield prefix + b"+42 42 1000000\r\n", 0, b"\1"


def check_batches(binary):
    for i, (data, status, expected) in enumerate(batches(), 1):
        run = subprocess.run([binary], input=data, stdout=subprocess.PIPE, timeout=15)
        if (run.returncode, run.stdout) != (status, expected):
            raise ValueError(f"{binary.name} batch {i}: exit {run.returncode}, "
                             f"{len(run.stdout)} bytes {run.stdout[:16]!r}, expected {status}, {expected!r}")
    print(f"{binary.name}: {i} batch results matched")


def check(folder, *, binaries=None):
    data = bytearray()
    expected = bytearray()
    for n, d, limit in cases():
        data.extend(f"{n} {d} {limit}\n".encode("ascii"))
        expected.append(2 if d == 0 or limit > SCALE else int(n * SCALE <= d * limit))
    if hashlib.sha256(data).hexdigest() != "98805e1d1cfb8a4dd5a2aed7267d4a323c3f7e6cbd421d262d689b8c6a083ef0":
        raise ValueError("rate input corpus changed")
    digest = hashlib.sha256(expected).hexdigest()
    if len(expected) != 183377 or digest != "22ae3f316c6cac0af18f149ceccc9808eeb3eb9172bdf6ae681341c57f56c554":
        raise ValueError("unexpected reference corpus")
    if binaries is None:
        binaries = builds(folder, RATE / "reference.rs", RATE / "guard.rt")
    for binary in binaries:
        name = binary.name
        actual = subprocess.check_output([binary], input=bytes(data), timeout=60)
        if len(actual) != len(expected):
            raise ValueError(f"{name}: got {len(actual)} bytes, expected {len(expected)}")
        if actual != expected:
            i = next(i for i, b in enumerate(actual) if b != expected[i])
            raise ValueError(f"{name}: {data.splitlines()[i]!r} got {actual[i]}, expected {expected[i]}")
        print(f"{name}: {len(expected)} cases matched, sha256 {digest}")
        check_batches(binary)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
