#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the Rattle linker's caller/leaf path and compact proof controls."""
import argparse
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
from unittest.mock import patch

from equivalent import compare
import verified
import verified_call as call
from verified import HERE


def refuse(operation, message):
    try:
        operation()
    except ValueError as error:
        if message not in str(error):
            raise
    else:
        raise AssertionError(f"accepted invalid input, expected {message!r}")


def check_link(kit, source, root):
    path = root / "verified.rt"
    path.write_bytes(call.parse(source)[5])
    output = root / "candidate"
    for caller, helper, message in (
            ("affine", "affine", "distinct local"),
            ("affine", "missing", "no reachable word entry"),
            ("product", "affine", "unresolved relocations"),
            ("main", "product", "expected a single returning word call")):
        result = subprocess.run([kit / "compile-native.sh", "--word-call", caller, helper, path, output],
                                capture_output=True, text=True, timeout=180)
        if result.returncode != 1 or message not in result.stderr or output.exists() or output.is_symlink():
            raise ValueError((caller, helper, result.returncode, result.stderr[-500:]))
    print("self, missing, reversed and unsupported call rejected before output", flush=True)


def controls(checker, kit, source, directory, root):
    raw = (directory / "program").read_bytes()
    start = call.IMAGES["HEADER"] + 15 * 4
    region = struct.unpack_from(f"<{(len(raw)-start)//4 - 17}I", raw, start)
    i, = [j for j, word in enumerate(region) if word >> 26 == 0x25]
    helper = i + (region[i] & 0x3FFFFFF)

    def changed(index, word):
        data = bytearray(raw)
        struct.pack_into("<I", data, start + 4 * index, word)
        return bytes(data)

    refuse(lambda: call.derive_compact(source, raw[:-4]), "two returning functions")
    for data in (changed(i, region[i]+1), changed(i, 0x97FFFFFF),
                 changed(helper-1, 0xD503201F), changed(-1, 0xD503201F)):
        refuse(lambda: call.derive_compact(source, data), "compact call")
    # Preserve the file, instruction trace and layout agreement, but change
    # the saved source register. Only machine semantics can reject this.
    spill = region.index(0xF9000086)
    mutated = call.derive_compact(source, changed(spill, 0xF9000087))
    refuse(lambda: call.check(checker, mutated), "in `nested`")

    # Keep a correct BL and returning leaf, but swap MUL for ADD. The
    # candidate still has the right shape and the target is in bounds.
    if region[helper] != 0x9B067CE7:
        raise AssertionError("expected product helper")
    swapped = call.derive_compact(source, changed(helper, 0x8B0600E7))
    refuse(lambda: call.LEAVES["check_module"](checker, swapped["Leaf.antt"].decode(), 2), "in `leaf_0`")
    refuse(lambda: call.LEAVES["check_module"](checker, swapped["Program.antt"].decode(), 1), "in `nested`")
    # Reverse the signed stack guard. The taken edge leads to the trap.
    guard = region.index(0x5400016B)
    trapped = call.derive_compact(source, changed(guard, region[guard] ^ 1))
    refuse(lambda: call.check(checker, trapped), "in `nested`")

    # A real linker can return a valid but different candidate. A matching
    # proof must not authorize the later replacement.
    candidate = None
    real = call.check

    def link(args, **kwargs):
        nonlocal candidate
        candidate = Path(args[-1])
        candidate.write_bytes(raw)

    def replace_after_proof(tool, files):
        with patch("subprocess.run", run):
            real(tool, files)
        candidate.write_bytes(changed(spill, 0xF9000087))

    run = subprocess.run
    failed = root / "failed"
    with patch("subprocess.run", link), patch.object(call, "check", replace_after_proof):
        refuse(lambda: call.build(checker, kit, source, failed, compact=True), "changed during proof")
    if failed.exists():
        raise AssertionError("published changed program")
    print("wrong BL, trap, guard, helper, wrapper, length, spill and late replacement rejected", flush=True)


def test(checker, kit, root):
    legacy = runpy.run_path(str(HERE / "test-call.py"))
    nested = (HERE / "nested.rt").read_bytes()
    check_link(kit, nested, root)
    for rhs in (b"b", b"a", b"1"):
        source = nested.replace(b"+ b)", b"+ " + rhs + b")").replace(b"wrapping_add(b)", b"wrapping_add(" + rhs + b")")
        directory = root / rhs.decode()
        digest = call.build(checker, kit, source, directory, compact=True, check_pie=True)
        if call.verify(checker, source, directory, compact=True) != digest:
            raise ValueError("compact replay mismatch")
        legacy["execute"](directory / "program", rhs)
        print(rhs.decode(), "native call and reference PIE agree", digest, flush=True)
    controls(checker, kit, nested, root / "b", root)
    scaled = (HERE / "scaled.rt").read_bytes()
    other = root / "scaled"
    call.build(checker, kit, scaled, other, compact=True, check_pie=True)
    legacy["execute"](other / "program", b"0")
    altered = scaled.replace(b".wrapping_sub(b)", b".wrapping_add(b)")
    files = call.derive_compact(altered, (other / "program").read_bytes())
    refuse(lambda: call.check(checker, files), "in `nested`")
    print("post-call subtraction and multiplication checked, changed operator refused", flush=True)
    product = nested.split(b"\n\n", 1)[0] + b"\n"
    simple = root / "product"
    verified.build(checker, kit, product, simple, compact=True)
    compare(checker, (product, simple), (scaled, other),
            right_call=True, left_compact=True, right_compact=True)
    print("proved cancellation across a call and multiplication for all u64 inputs", flush=True)
    inline = (HERE / "affine.rt").read_bytes()
    flat = root / "flat"
    verified.build(checker, kit, inline, flat, compact=True)
    compare(checker, (nested, root / "b"), (inline, flat),
            left_call=True, left_compact=True, right_compact=True)
    print("compact call and inline outputs proved identical for every input", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.checker.resolve(), args.kit.resolve(), Path(tmp))
