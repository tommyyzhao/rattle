#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build or replay the Linux ARM64 source-to-stdout regression suite."""
import argparse
import operator
from pathlib import Path
import random
import runpy
import struct
import subprocess
import tempfile

from equivalent import compare
from verified import HERE, LEAVES, machine_modules, read_bundle


def fixtures():
    sources = {name: (HERE / f"{name}.rt").read_bytes() for name in ("affine", "offset", "xor")}
    for op, sign in ((b"and", b"&"), (b"or", b"|")):
        sources[op.decode()] = sources["xor"].replace(b"xor", op).replace(b" ^ ", b" " + sign + b" ")
    sources["two"] = sources["affine"].replace(b"affine", b"identity").replace(
        b"(a * b + b) % 2 ^ 64", b"a").replace(b"a.wrapping_mul(b).wrapping_add(b)", b"a")
    sources["one"] = sources["two"].replace(b"    a\n", b"    a.wrapping_sub(b).wrapping_add(b)\n")
    for case in ("witness", "wordmath", "chains"):
        body = (HERE / f"{case}.rt").read_text().split("#[unconfined]")[0]
        for decl in LEAVES["FUNCTION"].finditer(body):
            sources[decl[1]] = ("// SPDX-License-Identifier: Apache-2.0\n" + decl[0] + "\n").encode()
    return sources


CASES = {
    "add_words": operator.add, "affine": lambda a, b: a * b + b, "and": operator.and_,
    "difference": operator.sub, "double_plus": lambda a, b: 2 * a + b,
    "larger": max, "minimum": min, "next_product": lambda a, b: a * b + a,
    "offset": lambda a, b: a + b - 48, "one": lambda a, b: a, "or": operator.or_,
    "product": operator.mul, "two": lambda a, b: a, "undo": lambda a, b: a, "xor": operator.xor,
}


def replay(checker, root):
    sources = fixtures()
    outputs = root / "programs"
    if sources.keys() != CASES.keys() or {p.name for p in outputs.iterdir()} != CASES.keys():
        raise ValueError("wrong set of test programs")
    modules = {}
    pairs = {}
    for index, (name, source) in enumerate(sources.items()):
        if (root / "sources" / f"{name}.rt").read_bytes() != source:
            raise ValueError(f"wrong test input for {name}")
        pairs[name] = (source, outputs / name)
        files = read_bundle(source, outputs / name, exact=True)
        modules.update(machine_modules(files, exact=True, prefix=f"Case{index}"))
    LEAVES["check_modules"](checker, modules)
    reports = [compare(checker, pairs[name], pairs["two"]) for name in ("one", "undo")]
    if reports[0] == reports[1]:
        raise ValueError("comparison lost source identity")
    print("60 declarations and two bytewise agreement proofs passed", flush=True)


def execute(root):
    mask = (1 << 64) - 1
    rng = random.Random(87420)
    inputs = [(a, b) for a in (0, 1, 47, 48, 1 << 63, mask) for b in (0, 1, 48, mask)]
    inputs.extend((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(104))
    for name, reference in CASES.items():
        program = root / "programs" / name / "program"
        for a, b in inputs:
            data = subprocess.check_output([program], input=struct.pack("<QQ", a, b), timeout=5)
            if data != struct.pack("<Q", reference(a, b) & mask):
                raise ValueError((name, a, b, data.hex()))
        for n in range(16):
            result = subprocess.run([program], input=b"X" * n, stdout=subprocess.PIPE, timeout=5)
            if (result.returncode, result.stdout) != (125, b""):
                raise ValueError((name, n, result))
        with open("/dev/full", "wb") as full:
            if subprocess.run([program], input=b"X" * 16, stdout=full, timeout=5).returncode != 126:
                raise ValueError(f"{name} did not report write failure")
    print("1920 full payloads, 240 short reads and 15 failed writes passed")


def build(checker, kit, root, native_link=False):
    sources = root / "sources"
    sources.mkdir()
    for name, source in fixtures().items():
        (sources / f"{name}.rt").write_bytes(source)
    batch = runpy.run_path(str(HERE / "verified-batch.py"))["batch"]
    batch(checker, kit, sorted(sources.glob("*.rt")), root / "programs", native_link=native_link)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--kit", type=Path, help="build from scratch, including Rattle source theorems")
    mode.add_argument("--replay", type=Path, help="check an existing sources/ and programs/ pair")
    parser.add_argument("--run", action="store_true", help="also execute trusted programs on Linux ARM64")
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--native-link", action="store_true", help="use the compiler's direct word linker")
    args = parser.parse_args()
    if args.native_link and args.replay:
        parser.error("--native-link requires --kit")
    with tempfile.TemporaryDirectory() as tmp:
        root = args.replay.resolve() if args.replay else Path(tmp)
        if args.kit:
            build(args.checker.resolve(), args.kit.resolve(), root, args.native_link)
        replay(args.checker.resolve(), root)
        if args.run:
            execute(root)
