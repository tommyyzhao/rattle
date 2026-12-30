#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a freshly checked function and test that invalid packages fail closed."""
import argparse
from pathlib import Path
import operator
import random
import struct
import subprocess
import tempfile

from verified import HERE, LEAVES, build, derive, prepare, verify


def reject(operation, diagnostic):
    try:
        operation()
    except ValueError as error:
        if diagnostic not in str(error):
            raise
    else:
        raise ValueError(f"missing rejection: {diagnostic}")


def test_agreement(checker, kit, work):
    from equivalent import compare
    template = (HERE / "affine.rt").read_bytes()
    reduced = template.replace(b"affine", b"identity").replace(
        b"(a * b + b) % 2 ^ 64", b"a").replace(b"a.wrapping_mul(b).wrapping_add(b)", b"a")
    expanded = reduced.replace(b"    a\n", b"    a.wrapping_sub(b).wrapping_add(b)\n")
    different = reduced.replace(b"    a\n", b"    b\n").replace("≡ a".encode(), "≡ b".encode())
    left = (expanded, work / "before")
    right = (reduced, work / "after")
    other = (different, work / "different")
    for source, directory in (left, right, other):
        build(checker, kit, source, directory, exact=True)
    if (left[1] / "program").read_bytes() == (right[1] / "program").read_bytes():
        raise ValueError("expected two distinct executable traces")
    compare(checker, left, right)
    reject(lambda: compare(checker, left, other), "TypeMismatch: in `agreement`")
    for a, b in [(0, 1), (0, (1 << 64) - 1), (42, 0), ((1 << 64) - 1, 17)]:
        data = struct.pack("<QQ", a, b)
        for _, folder in (left, right):
            if subprocess.check_output([folder / "program"], input=data, timeout=5) != data[:8]:
                raise ValueError(f"wrong identity result for {a}, {b}")
    print("two different ELFs agreed, a valid different result failed agreement", flush=True)


def test_bits(checker, kit, work):
    template = (HERE / "xor.rt").read_bytes()
    mask = (1 << 64) - 1
    rng = random.Random(311)
    pairs = [(0, 0), (0, 1), (mask, 1 << 63), (mask, mask)]
    pairs += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(124)]
    for op, sign, expected in (("and", b"&", operator.and_), ("or", b"|", operator.or_), ("xor", b"^", operator.xor)):
        source = template.replace(b"xor", op.encode()).replace(b" ^ ", b" " + sign + b" ")
        out = work / op
        if build(checker, kit, source, out, exact=True) != verify(checker, source, out, exact=True):
            raise ValueError(f"{op} digest mismatch")
        for a, b in pairs:
            data = struct.pack("<QQ", a, b)
            if subprocess.check_output([out / "program"], input=data, timeout=5) != struct.pack("<Q", expected(a, b)):
                raise ValueError((op, a, b))
    wrong = template.replace(b"bit_xor", b"bit_or")
    bad = work / "wrong-bits"
    reject(lambda: build(checker, kit, wrong, bad, exact=True), "stdout_xor_words`")
    if bad.exists():
        raise ValueError("published XOR with the OR contract")
    print("384 bitwise outputs checked and the OR contract rejected for XOR", flush=True)


def test_offset(checker, kit, work):
    source = (HERE / "offset.rt").read_bytes()
    for token in (b"048", b"0x30", b"-48", b"1_000", b"18446744073709551616"):
        reject(lambda: prepare(source.replace(b"sub(48)", b"sub(" + token + b")")),
               "unsigned 64-bit" if token.startswith(b"1844") else "unsupported expression")
    reject(lambda: prepare(source.replace(b"- 48)", b"- 18446744073709551616)")),
           "unsigned 64-bit")
    prepare(source.replace(b"48", b"18446744073709551615"))
    out = work / "offset"
    if build(checker, kit, source, out) != verify(checker, source, out):
        raise ValueError("offset digest mismatch")
    mask = (1 << 64) - 1
    for a, b in ((0, 0), (0, 47), (47, 1), (mask, 49), (mask, mask)):
        actual = subprocess.check_output([out / "program"], input=struct.pack("<QQ", a, b), timeout=5)
        if actual != struct.pack("<Q", (a + b - 48) & mask):
            raise ValueError((a, b, actual))
    bad = work / "wrong-offset"
    reject(lambda: build(checker, kit, source.replace(b"- 48)", b"- 47)"), bad), "stdout_offset`")
    if bad.exists():
        raise ValueError("published an executable for an incorrect constant")
    print("decimal bounds, wraparound, replay and altered constant checked", flush=True)


def test(checker, kit, work):
    expected = (HERE / "affine.rt").read_bytes()
    out = work / "bundle"
    digest = build(checker, kit, expected, out)
    if verify(checker, expected, out) != digest:
        raise ValueError("replay digest mismatch")
    # Check the exact-source mode against the same application bytes.
    exact = work / "exact"
    exact.mkdir()
    files = derive(expected, (out / "linked.elf").read_bytes(), exact=True)
    for name, data in files.items():
        (exact / name).write_bytes(data)
    if verify(checker, expected, exact, exact=True) != digest:
        raise ValueError("source binding changed executable")
    reject(lambda: verify(checker, expected, out, exact=True), "Program.antt differs")
    proof = files["Program.antt"].decode()
    for bad in (proof.replace("0x0000002F", "0x00000030", 1),
                proof.replace("holds (mul3", "holds (add3")):
        reject(lambda: LEAVES["check_modules"](checker, {"Program": (bad, 1)}), "stdout_affine`")
    print("exact source checked, changed bytes and predicate refused", flush=True)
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
        test_offset(args.checker.resolve(), args.kit.resolve(), Path(tmp))
        test_bits(args.checker.resolve(), args.kit.resolve(), Path(tmp))
        test_agreement(args.checker.resolve(), args.kit.resolve(), Path(tmp))
