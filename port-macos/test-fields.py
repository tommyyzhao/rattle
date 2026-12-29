#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare scalar field decoding across calls against Python integer arithmetic."""
import hashlib
import itertools
from pathlib import Path
import random
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "examples/rate/fields.rs"
MAX = 2**64 - 1


def cases():
    rng = random.Random(129)
    for width in (8, 16, 32, 64):
        half = 2 ** (width - 1)
        mask = 2 * half - 1
        # Isolate each comparison by keeping the other three permissive.
        edges = sorted({0, 1, half - 1, half, half + 1, mask - 1, mask,
                        (mask + 1) & MAX, MAX, 2**63 - 1, 2**63})
        for x, y in itertools.product(range(256) if width == 8 else edges, repeat=2):
            yield width, x, y, 0, 0, half - 1, 0
            yield width, x, half, 0, 0, (y - half) & MAX, 0
            yield width, 0, 0, x, y, 0, MAX
            yield width, 0, 0, x, mask, 0, y
        for _ in range(12500):
            yield width, *(rng.getrandbits(64) for _ in range(6))


def coupled_cases():
    """Flip one bit with both signed and unsigned comparisons at their boundaries."""
    for width in (8, 16, 32, 64):
        sign = 1 << (width - 1)
        mask = 2 * sign - 1
        high = (mask + 1) & MAX
        # A negative adjustment can coincide with counters carrying high bits
        # that must be discarded. The last two bounds stay full width.
        for words in [(mask, mask, high | 1, high | 3, MAX, 1),
                      (sign, sign, mask, mask, (-sign) & MAX, mask),
                      (sign - 1, sign - 1, sign, sign, sign - 1, sign),
                      (0, 0, 0, 0, 0, 0)]:
            yield width, *words
            for i in range(len(words)):
                for bit in range(64):
                    changed = list(words)
                    changed[i] ^= 1 << bit
                    yield width, *changed


def signed(n, width):
    half = 2 ** (width - 1)
    return (n + half) % (2 * half) - half


def decision(width, value, floor, used, limit, ceiling, remaining):
    if not signed(floor, width) <= signed(value, width) <= signed(ceiling, 64):
        return 2
    return int(used % 2**width <= min(limit % 2**width, remaining))


def check(folder):
    data, expected = bytearray(), bytearray()
    for row in cases():
        data.extend((" ".join(map(str, row)) + "\n").encode("ascii"))
        expected.append(decision(*row))
    digest = hashlib.sha256(expected).hexdigest()
    if len(expected) != 313308 or digest != "71e88691855648bcb493244d37e9f4a8420485594105cefd5ce3a528f23cf037":
        raise ValueError("unexpected field corpus")
    for row in coupled_cases():
        data.extend((" ".join(map(str, row)) + "\n").encode("ascii"))
        expected.append(decision(*row))
    digest = hashlib.sha256(expected).hexdigest()
    if len(expected) != 319468 or digest != "b647d3447f0871f844a36e83e814a5ae97c868f867c6adc3cc09b226f50f92cb":
        raise ValueError("unexpected coupled field corpus")
    source = folder / "fields.rt"
    source.write_bytes(b"#![dialect(Rust)]\n" + SOURCE.read_bytes())
    for name, command in [
        ("rust", ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes", SOURCE, "-o"]),
        ("baseline", [HERE / "compile.sh", "--proved", source]),
        ("optimized", [HERE / "compile.sh", source]),
    ]:
        binary = folder / name
        subprocess.run([*command, binary], check=True, timeout=180)
        result = subprocess.run([binary], input=bytes(data), capture_output=True, timeout=90, check=True)
        if result.stderr or len(result.stdout) != len(expected):
            raise ValueError(f"{name}: {len(result.stdout)} bytes, stderr {result.stderr[:200]!r}")
        if result.stdout != expected:
            i = next(i for i, value in enumerate(result.stdout) if value != expected[i])
            raise ValueError(f"{name}: {data.splitlines()[i]!r} got {result.stdout[i]}, expected {expected[i]}")
        print(f"{name}: {len(expected)} cases matched, sha256 {digest}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
