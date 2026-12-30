#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the direct BL, nested return, spill, frame and source claims."""
import argparse
from pathlib import Path
import random
import struct
import subprocess
import tempfile

import verified
from equivalent import compare
from verified_call import HERE, LEAVES, build, derive, verify


def reject(checker, module, label):
    try:
        LEAVES["check_module"](checker, module, 1)
    except ValueError as error:
        if "in `nested`" not in str(error):
            raise
    else:
        raise AssertionError(f"accepted changed {label}")
    print(f"rejected changed {label}", flush=True)


def execute(program, rhs):
    mask = (1 << 64) - 1
    rng = random.Random(280)
    pairs = [(a, b) for a in (0, 1, mask, 1 << 63) for b in (0, 1, mask, 1 << 63)]
    pairs += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(112)]
    for a, b in pairs:
        out = subprocess.check_output([program], input=struct.pack("<QQ", a, b), timeout=5)
        if out != struct.pack("<Q", (a * b + {b"a": a, b"b": b, b"1": 1, b"0": 0}[rhs]) & mask):
            raise ValueError((a, b, out))
    for size in range(16):
        r = subprocess.run([program], input=b"x" * size, stdout=subprocess.PIPE, timeout=5)
        if (r.returncode, r.stdout) != (125, b""):
            raise ValueError((size, r))
    with open("/dev/full", "wb") as full:
        if subprocess.run([program], input=b"x" * 16, stdout=full, timeout=5).returncode != 126:
            raise ValueError("expected failed write")


def test(checker, kit, root):
    source = (HERE / "nested.rt").read_bytes()
    for rhs in (b"b", b"a", b"1"):
        case = source.replace(b"+ b)", b"+ " + rhs + b")").replace(b"wrapping_add(b)", b"wrapping_add(" + rhs + b")")
        dest = root / rhs.decode()
        digest = build(checker, kit, case, dest)
        if verify(checker, case, dest) != digest:
            raise ValueError("replay mismatch")
        execute(dest / "program", rhs)
        print(f"{rhs.decode()} checked, replayed and ran {digest}", flush=True)

    bundle = root / "b"
    inline = (HERE / "affine.rt").read_bytes()
    flat = root / "flat"
    verified.build(checker, kit, inline, flat, exact=True)
    left, right = (source, bundle), (inline, flat)
    compare(checker, left, right, left_call=True)
    compare(checker, right, left, right_call=True)
    different = source.replace(b"+ b)", b"+ 1)").replace(b"wrapping_add(b)", b"wrapping_add(1)")
    try:
        compare(checker, left, (different, root / "1"), left_call=True, right_call=True)
    except ValueError as error:
        if "in `agreement`" not in str(error):
            raise
    else:
        raise AssertionError("proved different call results equal")
    print("call and inline agreed both ways, different addend refused", flush=True)

    raw = (bundle / "linked.elf").read_bytes()
    module = (bundle / "Program.antt").read_text()
    caller, = LEAVES["symbols"](raw, {b"verified::affine": None}).values()
    bl, = [w for w in caller[1] if w >> 26 == 0x25]
    # Change the ELF, header equality and trace together. The failure
    # must come from semantics even with matching instruction witnesses.
    for label, old, new in (("call", bl, bl + 1), ("spill", 0xF9000086, 0xF9000087),
                            ("frame", 0x910041E4, 0x910061E4), ("return", 0xF840849E, 0xF840049E)):
        token = f"0x{old:08X}"
        if module.count(token) < 4:
            raise AssertionError(f"no instruction witness for {label}")
        reject(checker, module.replace(token, f"0x{new:08X}"), label)
    for label, case in (("source bytes", source + b"\n"),
                        ("caller contract", source.replace(b"+ b)", b"+ a)")),
                        ("helper contract", source.replace(b"(a * b)", b"(a + b)"))):
        reject(checker, derive(case, raw)["Program.antt"].decode(), label)
    program = bundle / "program"
    program.write_bytes(program.read_bytes()[:-4])
    try:
        verify(checker, source, bundle)
    except ValueError as error:
        if "program differs" not in str(error):
            raise
    else:
        raise AssertionError("accepted truncated ELF")
    print("384 outputs, 48 short reads and three failed writes passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.checker.resolve(), args.kit.resolve(), Path(tmp))
