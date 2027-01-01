#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay translation validation on real images and independent source and binary faults."""
import argparse
from pathlib import Path
import runpy
import struct
import tempfile

HERE = Path(__file__).resolve().parent
VALIDATOR = runpy.run_path(str(HERE / "validate-leaves.py"))


def test(checker, wordmath):
    source = HERE / "wordmath.rt"
    validate = VALIDATOR["validate"]
    validate(checker, source, wordmath)
    data = wordmath.read_bytes()
    symbol = b"wordmath::difference"
    pc, words = VALIDATOR["symbols"](data, {symbol: None})[symbol]
    if words[0] != 0xCB0600E7 or words[-1] != 0xD65F03C0:
        raise ValueError("expected the linked SUB through RET")
    # Hold the decoded words fixed while mutating the byte overlay alone.
    term = VALIDATOR["functions"](source.read_text())["difference"]
    damaged = bytearray(data)
    damaged[pc] ^= 1
    module, _ = VALIDATOR["generate_at"](source.read_bytes(), bytes(damaged),
                                         {symbol: term}, {symbol: (pc, words)}, loaded=True)
    VALIDATOR["expect_rejection"](checker, module, 3, "loaded_0")
    print("rejected mismatched ELF byte")

    # Insert MOVZ X27,#1 before the real arithmetic. The earlier arithmetic
    # and return theorems still hold. Only the X27 frame should reject this.
    clobber = 0xD280003B
    damaged = bytearray(data)
    struct.pack_into("<I", damaged, pc - 4, clobber)
    module, _ = VALIDATOR["generate_at"](source.read_bytes(), bytes(damaged),
                                         {symbol: term}, {symbol: (pc - 4, (clobber, *words))}, loaded=True)
    VALIDATOR["expect_rejection"](checker, module, 3, "loaded_0")
    print("rejected X27 clobber before subtraction")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        altered = root / "wordmath.rt"
        binary = root / "app"
        altered.write_text(source.read_text().replace("a.wrapping_sub(b)", "b.wrapping_sub(a)"))
        for label, offset, replacement in (
            ("altered expression", None, None),
            ("incorrect arithmetic", 0, 0x8B0600E7),
            ("wrong return register", len(words) - 1, 0xD65F0200),
            ("unknown instruction", 0, 0),
        ):
            damaged = bytearray(data)
            if offset is not None:
                struct.pack_into("<I", damaged, pc + offset * 4, replacement)
            binary.write_bytes(damaged)
            try:
                validate(checker, altered if offset is None else source, binary)
            except ValueError as error:
                if "in `leaf_0`" not in str(error):
                    raise
            else:
                raise ValueError(f"accepted {label}")
            print(f"rejected {label}")
        for body in ("a.wrapping_sub(b); a", "a + b", "a.wrapping_add(c)", "mystery(a, b)"):
            try:
                VALIDATOR["functions"](source.read_text().replace("a.wrapping_sub(b)", body))
            except ValueError:
                continue
            raise ValueError(f"unexpected syntax accepted: {body}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("wordmath", type=Path)
    args = parser.parse_args()
    test(args.checker.resolve(), args.wordmath)
