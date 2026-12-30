#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check core once, then prove and build independent exact-source programs."""
import argparse
from pathlib import Path
import re
import runpy
import tempfile

from host_id import compiler_id
from verified import HERE, build, prepare


def batch(checker, kit, paths, destination, *, native_link=False):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    sources = {}
    for path in paths:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9-]*\.rt", path.name) or path.stem in sources:
            raise ValueError("expected distinct simple .rt filenames")
        source = path.read_bytes()
        prepare(source)
        sources[path.stem] = source
    if not sources:
        raise ValueError("no input programs")
    compiler = (kit / "rattle-host").resolve()
    identity = compiler_id(compiler)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        checks = work / "checks"
        checks.mkdir()
        runpy.run_path(str(HERE / "prove-witness.py"))["prove"](
            compiler, HERE.parents[1] / "rattle", checks, "aarch64-linux", pure=sources.values())
        outputs = work / "outputs"
        outputs.mkdir()
        digests = {}
        for name, source in sources.items():
            if compiler_id(compiler) != identity:
                raise ValueError("compiler changed after source checking")
            digests[name] = build(checker, kit, source, outputs / name, exact=True, native_link=native_link)
            print(f"checked {name} SHA256 {digests[name]}", flush=True)
        if compiler_id(compiler) != identity:
            raise ValueError("compiler changed during batch")
        outputs.rename(destination)
        return digests


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--kit", type=Path, default=Path("rattle-linux-cli"))
    parser.add_argument("--native-link", action="store_true", help="require direct Rattle ELF emission")
    args = parser.parse_args()
    batch(args.checker.resolve(), args.kit.resolve(), args.sources, args.directory, native_link=args.native_link)
