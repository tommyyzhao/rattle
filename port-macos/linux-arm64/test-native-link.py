#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise direct Linux word linking and rejection before publication."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile
from unittest.mock import patch

from verified import HERE, LEAVES, build, machine_modules, prepare, read_bundle, verify


def reject(command, message, output):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, timeout=180)
    if not result.returncode or message not in result.stderr or output.exists():
        raise ValueError((result.returncode, message, result.stderr[-700:]))


def test(kit, checker, root):
    source = (HERE / "offset.rt").read_bytes()
    path = root / "verified.rt"
    path.write_bytes(prepare(source))
    candidate = root / "candidate"
    command = [kit / "rattle", "build", "--unproved", "-O3", "--no-fallback",
               "--crate-name", "verified", "--output", candidate]
    option = ["--word-entry", "offset"]
    reject([v for v in command if v != "--no-fallback"] + option, "--word-entry requires", candidate)
    reject([v for v in command if v != "-O3"] + ["--baseline"] + option, "--no-fallback", candidate)
    for extra in (["--whole-program"], ["-g"]):
        reject(command + option + extra, "--word-entry requires", candidate)
    for bad in (option * 2, ["--word-entry", "other::offset"]):
        reject(command + bad, "expected one local --word-entry", candidate)
    for name, error in (("missing", "no reachable word entry"), ("main", "relocations in word entry")):
        reject([kit / "compile-native.sh", "--word-entry", name, path, candidate], error, candidate)
    print("wrong modes, duplicate, foreign, absent and non-leaf entries rejected", flush=True)

    bundle = root / "bundle"
    digest = build(checker, kit, source, bundle, native_link=True, exact=True)
    if verify(checker, source, bundle, exact=True) != digest:
        raise ValueError("native image did not replay")
    for a, b in ((0, 0), (47, 1), (50, 4), ((1 << 64) - 1, 48)):
        data = subprocess.check_output([bundle / "program"], input=struct.pack("<QQ", a, b), timeout=5)
        if data != struct.pack("<Q", (a + b - 48) % (1 << 64)):
            raise ValueError((a, b))
    print(f"direct ELF checked, replayed and executed {digest}", flush=True)
    modules = machine_modules(read_bundle(source, bundle, exact=True), exact=True)
    observed, count = modules["Observed"]
    modules["Observed"] = (observed.replace("load 8 buffer u.bytes", "load 7 buffer u.bytes"), count)
    try:
        LEAVES["check_modules"](checker, modules)
    except ValueError as error:
        if "in `observed`" not in str(error):
            raise
    else:
        raise AssertionError("accepted a seven-byte observation")
    print("shortened observation refused", flush=True)

    # Use the real compiler outputs as a fixture for disagreement and
    # premature execution tests, without paying for four more compilations.
    for fault in ("entry", "leaf", "executable", "symlink"):
        def substitute(args, **kwargs):
            target = Path(args[-1])
            if args[1] == "--strict":
                target.write_bytes((bundle / "linked.elf").read_bytes())
                return
            if args[1:3] != ["--word-entry", "offset"]:
                raise AssertionError(args)
            if fault == "symlink":
                target.symlink_to(bundle / "program")
                return
            raw = bytearray((bundle / "program").read_bytes())
            if fault == "entry":
                raw[24] ^= 4
            if fault == "leaf":
                raw[232 + 14 * 4] ^= 1
            target.write_bytes(raw)
            target.chmod(0o755 if fault == "executable" else 0o644)

        bad = root / fault
        with patch.object(subprocess, "run", substitute):
            try:
                build(checker, kit, source, bad, native_link=True, exact=True)
            except ValueError as error:
                if "native word image differs" not in str(error):
                    raise
            else:
                raise AssertionError(f"accepted {fault}")
        if bad.exists():
            raise AssertionError(f"published {fault}")
    print("changed entry, changed instruction, executable and symlink refused", flush=True)

    checked = LEAVES["check_modules"]
    candidate = None

    def compile_copy(args, **kwargs):
        nonlocal candidate
        if args[1] == "--strict":
            Path(args[-1]).write_bytes((bundle / "linked.elf").read_bytes())
        else:
            candidate = Path(args[-1])
            candidate.write_bytes((bundle / "program").read_bytes())

    def change_after_check(*args):
        checked(*args)
        raw = bytearray(candidate.read_bytes())
        raw[232 + 14 * 4] ^= 1
        candidate.write_bytes(raw)
        # Preserve the inode to check its mode after the builder cleans up.
        (root / "changed").hardlink_to(candidate)

    late = root / "late"
    run = subprocess.run

    def dispatch(args, **kwargs):
        if args[0] == kit / "compile-native.sh":
            return compile_copy(args, **kwargs)
        return run(args, **kwargs)

    with patch.object(subprocess, "run", dispatch), patch.dict(LEAVES, check_modules=change_after_check):
        try:
            build(checker, kit, source, late, native_link=True, exact=True)
        except ValueError as error:
            if "changed during proof" not in str(error):
                raise
        else:
            raise AssertionError("published a changed candidate")
    if late.exists() or (root / "changed").stat().st_mode & 0o111:
        raise AssertionError("changed candidate exposed")
    print("same-size substitution after proof refused", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.kit.resolve(), args.checker.resolve(), Path(tmp))
