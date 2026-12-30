#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a freshly checked function and test that invalid packages fail closed."""
import argparse
from pathlib import Path
import random
import struct
import subprocess
import tempfile

from verified import HERE, build, prepare, verify


def reject(operation, diagnostic):
    try:
        operation()
    except ValueError as error:
        if diagnostic not in str(error):
            raise
    else:
        raise ValueError(f"missing rejection: {diagnostic}")


def test(checker, kit, work):
    expected = (HERE / "affine.rt").read_bytes()
    out = work / "bundle"
    digest = build(checker, kit, expected, out)
    if verify(checker, expected, out) != digest:
        raise ValueError("replay digest mismatch")
    rng = random.Random(700)
    mask = (1 << 64) - 1
    pairs = [(0, 0), (1, 2), (mask, mask), (1 << 63, 1 << 32)]
    pairs.extend((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(124))
    for a, b in pairs:
        output = subprocess.check_output([out / "program"], input=struct.pack("<QQ", a, b), timeout=5)
        if output != struct.pack("<Q", (a * b + b) & mask):
            raise ValueError((a, b, output))
    print("128 affine outputs passed", flush=True)
    reject(lambda: build(checker, kit, expected, out), "new output")
    reject(lambda: verify(checker, expected + b"\n", out), "function.rt differs")
    reject(lambda: prepare(expected + b"fn main() {}\n"), "expected one")
    reject(lambda: prepare(expected.replace(b"wrapping_mul", b"unknown")), "unsupported expression")
    for name in ("Leaf.antt", "Program.antt", "program", "function.rt"):
        path = out / name
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        reject(lambda: verify(checker, expected, out), f"{name} differs")
        path.write_bytes(data)
    # Replacing a proof with a matching-looking file cannot change the
    # claim since the checker regenerates it from the external input.
    link = out / "linked.elf"
    data = link.read_bytes()
    link.write_bytes(data + b"\0")
    reject(lambda: verify(checker, expected, out), "Leaf.antt differs")
    print("edited input, binary, proof, and linked file refused", flush=True)
    wrong = expected.replace(b"a * b + b", b"a * b + a")
    bad = work / "bad"
    reject(lambda: build(checker, kit, wrong, bad), "stdout_affine`")
    if bad.exists():
        raise ValueError("published an executable for a false contract")
    print("false contract rejected without publication")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.checker.resolve(), args.kit.resolve(), Path(tmp))
