#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise direct compiler startup and the failure path with real logic inputs."""
import argparse
from pathlib import Path
import resource
import runpy
import struct
import subprocess
import tempfile

from standalone import imports, validate

ROOT = Path(__file__).resolve().parents[2]


def controls(kit):
    image = bytearray((kit / "rattle-compiler.elf").read_bytes())
    table = (kit / "shims.txt").read_bytes()
    validate(bytes(image), table)
    _, symbols = imports(bytes(image), table)
    first, _ = symbols[table.splitlines()[0]]
    entry, = struct.unpack_from("<Q", image, 24)
    for pos in [entry + 12, entry + 16, *(first + 4*i for i in range(7)), len(image) - 1]:
        image[pos] ^= 1
        try:
            validate(bytes(image), table)
        except ValueError:
            pass
        else:
            raise ValueError(f"accepted damaged direct compiler at {pos}")
        image[pos] ^= 1
    print("rejected startup, guard, slot, register and trailer mutations", flush=True)


def refuse(kit, work):
    tree = ROOT / "rattle"
    logic = runpy.run_path(str(tree / "compiler/backend/arm64/logic.py"))
    target = "x86_64-linux"
    hashes = work / "hashes"
    hashes.write_text(logic["hashes"](str(tree), required=True, target=target))
    libs = ["--logic-hashes", hashes]
    for name, folder in logic["libraries"](target):
        libs.extend(["--logic", f"{name}={folder}"])
    output = work / "refused"
    args = ["logic", "--target", "aarch64-linux", "--threads", "1", "--crate-name", "core",
            "--library-crates", "core", "--output", output, *libs]

    def exercise(program, expected):
        for env in ({}, {"FIRST": "1", "SECOND": "2", "THIRD": "3"}):
            result = subprocess.run([program, *args], cwd=tree, env=env, timeout=180)
            if result.returncode != expected or output.exists() or output.is_symlink():
                raise ValueError(f"expected refusal {expected}, got {result.returncode}")

    compiler = kit / "rattle-compiler.elf"
    exercise(compiler, 125)
    print("missing proof host refused with status 125 for empty and populated environments")

    # Linux may already supply zero in X27. In a private test image, use
    # the known argc to compute the same X16 while seeding X27 with one.
    # Replace hosted transfers with a distinguishable exit(124) so even
    # a broken scan cannot dereference the sentinel as a table pointer.
    data = compiler.read_bytes()
    _, symbols = imports(data, (kit / "shims.txt").read_bytes())
    image = bytearray(data)
    entry, = struct.unpack_from("<Q", image, 24)
    argc_bytes = 8 * (len(args) + 1)
    if argc_bytes >= 4096:
        raise ValueError("argc no longer fits ADD immediate")
    struct.pack_into("<II", image, entry, 0xD280003B, 0x910003F0 | argc_bytes << 10)
    for pc, _ in symbols.values():
        struct.pack_into("<II", image, pc + 20, 0xD2800F80, 0x17FFFFFC)
    probe = work / "probe"
    probe.write_bytes(image)
    probe.chmod(0o700)
    exercise(probe, 125)
    # Revert only the envp instructions to the old X17 walk.
    struct.pack_into("<II", image, entry + 12, 0xF8408611, 0xB5FFFFF1)
    probe.write_bytes(image)
    exercise(probe, 124)
    print("nonzero initial X27 cleared, legacy scan reached the sentinel branch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
    controls(args.kit)
    with tempfile.TemporaryDirectory() as tmp:
        refuse(args.kit.resolve(), Path(tmp))
