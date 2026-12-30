#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate two-file deployments against the full exact-source suite."""
import argparse
from pathlib import Path
import runpy
import shutil
import tempfile

from verified import HERE, LEAVES, build, derive, machine_modules, verify


def reject(operation, message):
    try:
        operation()
    except ValueError as error:
        if message not in str(error):
            raise
    else:
        raise AssertionError(f"expected refusal containing {message!r}")


def test(checker, root, out, kit):
    reference = runpy.run_path(str(HERE / "test-batch.py"))
    modules = {}
    programs = out / "programs"
    programs.mkdir()
    full_size = compact_size = 0
    for i, (name, source) in enumerate(reference["fixtures"]().items()):
        full = root / "programs" / name
        if (full / "function.rt").read_bytes() != source:
            raise ValueError("reference input differs")
        compact = programs / name
        compact.mkdir()
        for filename in ("program", "function.rt"):
            shutil.copy(full / filename, compact)
        full_size += sum(p.stat().st_size for p in full.iterdir())
        compact_size += sum(p.stat().st_size for p in compact.iterdir())
        files = derive(source, (compact / "program").read_bytes(), exact=True, compact=True)
        modules.update(machine_modules(files, exact=True, prefix=f"Compact{i}"))
    LEAVES["check_modules"](checker, modules)
    print(f"{len(modules)} compact machine proofs, {full_size} full bytes, {compact_size} compact", flush=True)
    if kit:
        source = (HERE / "offset.rt").read_bytes()
        fresh = out / "fresh"
        digest = build(checker, kit, source, fresh, compact=True)
        if verify(checker, source, fresh, compact=True) != digest:
            raise ValueError("compact build did not replay")
        if (fresh / "program").read_bytes() != (programs / "offset/program").read_bytes():
            raise ValueError("single-link output differs")
    # Check copies, retaining the proven files for the caller.
    sample = out / "changed"
    shutil.copytree(programs / "affine", sample)
    path = sample / "program"
    source = (sample / "function.rt").read_bytes()
    raw = path.read_bytes()

    def check():
        verify(checker, source, sample, compact=True)

    for index in (24, 232, len(raw) - 4):
        path.write_bytes(raw[:index] + bytes([raw[index] ^ 4]) + raw[index+1:])
        reject(check, "standalone ELF layout")
    path.write_bytes(raw[:-1])
    reject(check, "standalone function length")
    # Keep the exact ELF envelope intact but change the multiply-add to
    # a multiply by making XZR the accumulator.
    index = 232 + 14 * 4
    word = int.from_bytes(raw[index:index+4], "little")
    if word != 0x9B0618E6:
        raise ValueError(f"review the new affine opcode {word:#x}")
    path.write_bytes(raw[:index] + (word | (31 << 10)).to_bytes(4, "little") + raw[index+4:])
    reject(check, "in `leaf_0`")
    path.write_bytes(raw)
    reject(lambda: verify(checker, source + b"\n", sample, compact=True), "function.rt differs")
    (sample / "function.rt").write_bytes(source + b"\n")
    reject(lambda: verify(checker, source + b"\n", sample, compact=True), "in `stdout_affine`")
    path.unlink()
    path.symlink_to((programs / "affine/program").resolve())
    reject(check, "regular files")
    print("wrapper, truncation, multiply, exact source and symlink controls passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--kit", type=Path, help="also build a fresh compact program")
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.checker.resolve(), args.root, Path(tmp), args.kit.resolve() if args.kit else None)
