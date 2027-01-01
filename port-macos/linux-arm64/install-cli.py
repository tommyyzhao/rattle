#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble a relocatable ARM64 CLI from a compiler stage and its library."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from bootstrap import LIBRARY, HERE, PORT
from host_id import build_id
from standalone import validate

WRAPPER = """#!/bin/bash
set -eu
ulimit -s 65536
here=$(cd "$(dirname "$0")" && pwd -P)
exec "$here/rattle-host" "$@"
"""


def reuse_library(kit, source):
    """Import a trusted standalone kit's application objects after a fixed-point rebuild."""
    names = LIBRARY.split(",")
    target = kit / "optimized"
    target.mkdir()
    # Validate copies in the still-private destination. A manifest with
    # a missing line or a path outside the known set cannot select inputs.
    for name in ("inputs", "objects", *(name + ".object" for name in names)):
        path = source / "optimized" / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"expected a regular optimized library file: {name}")
        shutil.copyfile(path, target / name)
    inputs = ["front", *(f"mir/{name}.rtb" for name in names)]
    objects = [f"./{name}.object" for name in sorted(names)]
    for base, files, manifest in ((kit, inputs, "inputs"), (target, objects, "objects")):
        if subprocess.check_output(["sha256sum", *files], cwd=base) != (target / manifest).read_bytes():
            raise ValueError(f"optimized library {manifest} mismatch")


def install(stage, library, output, optimize=False, llvm=False, standalone=False, *, reuse=None):
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        kit = Path(tmp) / "cli"
        kit.mkdir()
        if llvm:
            shutil.copy(stage, kit / "llvm-cli")
            (kit / "rattle-host").symlink_to("llvm-cli")
        else:
            for name in ("rattle-compiler.elf", "shims.txt"):
                shutil.copy(stage / name, kit)
            (kit / "rattle-compiler.elf").chmod(0o644)
            if not standalone:
                shutil.copy(stage / "rattle-host", kit)
        if standalone:
            target = "rattle-compiler.elf"
            validate((kit / target).read_bytes(), (kit / "shims.txt").read_bytes())
        else:
            target = "rattle-host"
            build_id(kit / target)
        (kit / target).chmod(0o755)
        (kit / "rattle").write_text(WRAPPER.replace("rattle-host", target))
        (kit / "rattle").chmod(0o755)
        (kit / "front").symlink_to(target)
        (kit / "mir").mkdir()
        for name in LIBRARY.split(","):
            for ext in ("rti", "rtc", "object"):
                shutil.copy(library / f"{name}.{ext}", kit)
            (kit / f"{name}.rto").symlink_to(f"{name}.object")
            shutil.copy(library / f"mir/{name}.rtb", kit / "mir")
            (kit / f"{name}.rtb").symlink_to(f"mir/{name}.rtb")
        for name in ("compile-native.sh", "dev.sh", "dev-check.c", "prepare-library.sh", "object-cache.py",
                     "test-cli.py", "witness.rt", "wordmath.rt", "chains.rt", "CLI.md", "NATIVE.md"):
            shutil.copy(HERE / name, kit)
        for name in ("compile-native.sh", "dev.sh", "prepare-library.sh"):
            (kit / name).chmod(0o755)
        root = PORT.parent
        for name in ("LICENSE", "NOTICE", "rattle/NOTICE", "antt/NOTICE.md", "antt/LICENSE"):
            path = kit / "notices" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(root / name, path)
        for folder in ("rattle/library", "rattle/compiler", "rattle/third_party", "antt/third_party"):
            for path in (root / folder).rglob("*"):
                if path.name.startswith(("LICENSE", "LICENCE", "NOTICE", "COPYING", "UNLICENSE")) and path.is_file():
                    dest = kit / "notices" / path.relative_to(root)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, dest)
        if subprocess.check_output([kit / "rattle", "--print", "target-list"]) != b"aarch64-linux\n":
            raise ValueError("expected a Linux ARM64 compiler")
        if reuse is not None:
            reuse_library(kit, reuse)
        elif optimize:
            subprocess.run([kit / "prepare-library.sh", kit], check=True)
        if optimize or reuse is not None:
            for name in LIBRARY.split(","):
                (kit / f"{name}.rts").symlink_to(f"optimized/{name}.object")
        kit.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path, help="cli-build.py output")
    parser.add_argument("library", type=Path, help="matching library objects, interfaces and mir/ directory")
    parser.add_argument("destination", type=Path)
    library_modes = parser.add_mutually_exclusive_group()
    library_modes.add_argument("--optimize", action="store_true",
                               help="precompile seven optimized library objects for separate builds")
    library_modes.add_argument("--reuse-optimized", type=Path, metavar="KIT",
                               help="copy matching prepared application objects from a trusted standalone kit")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--standalone", action="store_true",
                       help="install the guarded compiler without a proof host")
    modes.add_argument("--llvm", action="store_true",
                        help="stage is the single executable linked by llvm-seed.py --shims")
    args = parser.parse_args()
    if args.destination.exists() or args.destination.is_symlink():
        parser.error("choose a new destination")
    if args.reuse_optimized and not args.standalone:
        parser.error("--reuse-optimized requires --standalone")
    install(args.stage.resolve(), args.library.resolve(), args.destination.resolve(), args.optimize,
            args.llvm, args.standalone, reuse=args.reuse_optimized)
