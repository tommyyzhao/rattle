#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check source contracts and optimized ARM64 images from the same example files."""
from hashlib import sha256
from pathlib import Path
import argparse
import os
import resource
import runpy
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FIXTURES = ("witness", "wordmath", "chains")


def verify(compiler, tree, library, checker, destination, strict=False):
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
    identity = runpy.run_path(str(HERE / "host_id.py"))["compiler_id"]
    initial = identity(compiler)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp)
        if strict:
            kit = library
            if (kit / "rattle-host").resolve() != compiler or not (kit / "optimized/inputs").is_file():
                raise ValueError("--strict requires the optimized CLI kit containing this compiler")
        else:
            kit = work / "kit"
            kit.mkdir()
            (kit / "front").symlink_to(compiler)
            (kit / "mir").symlink_to(library / "mir")
            for crate in ("core", "std"):
                for ext in ("rtc", "rti"):
                    path = f"{crate}.{ext}"
                    (kit / path).symlink_to(library / path)
            shutil.copy(HERE / "compile-native.sh", kit)
            (kit / "compile-native.sh").chmod(0o755)
        sources = work / "sources"
        sources.mkdir()
        for name in FIXTURES:
            shutil.copyfile(HERE / f"{name}.rt", sources / f"{name}.rt")
        # No prior checked-logic directory, compiler objects or result cache.
        checks = work / "checks"
        checks.mkdir()
        runpy.run_path(str(HERE / "prove-witness.py"))["prove"](
            compiler, tree, checks, "aarch64-linux", sources)
        out = work / "output"
        out.mkdir()
        env = os.environ.copy()
        env.pop("RATTLE_OBJECT_CACHE", None)
        for name in FIXTURES:
            source = sources / f"{name}.rt"
            target = out / name
            flags = ["--strict", "--unique"] if strict else ["--unique"]
            subprocess.run(["bash", HERE / "compile-leaves.sh", *flags,
                            kit, checker, source, target], env=env, check=True)
            subprocess.run(["cmp", source, target / source.name], check=True)
            subprocess.run(["cmp", HERE / source.name, target / source.name], check=True)
        if identity(compiler) != initial:
            raise ValueError("compiler changed between source and executable checks")
        with (out / "SHA256SUMS").open("w") as file:
            for path in sorted(out.glob("*/*")) + sorted(out.glob("*/*/*")):
                if path.is_file():
                    file.write(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(out)}\n")
        out.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="Linux ARM64 rattle-host")
    parser.add_argument("tree", type=Path, help="Rattle tree with matching source and logic libraries")
    parser.add_argument("library", type=Path, help="native library interfaces and mir/ bodies")
    parser.add_argument("checker", type=Path, help="native AnTT checker")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--strict", action="store_true",
                        help="use the installed optimized library and require application -O3 without fallback")
    args = parser.parse_args()
    if args.destination.exists() or args.destination.is_symlink():
        parser.error("choose a new destination")
    verify(args.compiler.resolve(), args.tree.resolve(), args.library.resolve(),
           args.checker.resolve(), args.destination.resolve(), args.strict)
