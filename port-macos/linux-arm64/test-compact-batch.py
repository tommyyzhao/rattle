#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check all-or-nothing batch publication and replay on Linux ARM64."""
import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile
from unittest.mock import patch

from verified import HERE, LEAVES


def reject(operation, reason):
    try:
        operation()
    except ValueError as error:
        if reason not in str(error):
            raise
    else:
        raise AssertionError(f"expected rejection containing {reason!r}")


def test(checker, kit, root):
    batch = runpy.run_path(str(HERE / "verified-batch.py"))["compact_batch"]
    paths = [HERE / "affine.rt", HERE / "offset.rt"]
    whole = root / "whole"
    batch(checker, kit, paths, whole)
    batch(checker, None, paths[::-1], whole, replay=True)
    reject(lambda: batch(checker, None, paths[:1], whole, replay=True), "unexpected compact batch")
    reject(lambda: batch(checker, kit, paths * 2, root / "duplicate"), "distinct simple")
    reject(lambda: batch(checker, kit, paths, whole), "new output directory")
    failed = root / "failed"
    last = None

    run = subprocess.run

    def copy_candidate(args, **kwargs):
        nonlocal last
        if args[0] != kit / "compile-native.sh":
            return run(args, **kwargs)
        last = Path(args[-1])
        last.write_bytes((whole / args[2] / "program").read_bytes())

    def check_then_change(tool, modules):
        if len(modules) != 6 or failed.exists() or last.stat().st_mode & 0o111:
            raise AssertionError("expected two complete unpublished programs")
        check(tool, modules)
        data = last.read_bytes()
        last.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))

    # Substitute only the compiler call. Check the real batch proof, then
    # replace the second candidate while the first is still private.
    check = LEAVES["check_modules"]
    with patch("subprocess.run", copy_candidate), patch.dict(LEAVES, {"check_modules": check_then_change}):
        reject(lambda: batch(checker, kit, paths, failed), "changed during proof")
    if failed.exists():
        raise AssertionError("published a partial batch")

    target = whole / "offset/program"
    target.write_bytes((whole / "affine/program").read_bytes())
    reject(lambda: batch(checker, None, paths, whole, replay=True), "in `leaf_0`")
    print("duplicate, missing, substituted and changed-after-proof batch members rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.checker.resolve(), args.kit.resolve(), Path(tmp))
