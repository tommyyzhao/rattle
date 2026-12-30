#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rebuild the Rattle frontend twice on Linux ARM64 and check for a fixed point."""
import argparse
from pathlib import Path
import resource
import tempfile
import time

from bootstrap import PORT, bodies, install_library, package, run


def compare(previous, current, pattern):
    names = sorted(p.relative_to(current) for p in current.glob(pattern))
    old = sorted(p.relative_to(previous) for p in previous.glob(pattern))
    if not names or names != old:
        raise ValueError(f"{pattern}: different or empty file sets: {set(old) ^ set(names)}")
    for name in names:
        run("cmp", previous / name, current / name)
    print(f"matched {len(names)} {pattern}", flush=True)


def translator_from_source(work):
    # This crate has no external dependencies or build script. Use rustc
    # directly so a clean build needs no registry access or Cargo cache.
    target = work / "rattle-arm64"
    run("rustc", "--edition=2024", "--crate-name", "rattle_arm64", "-O",
        "-C", "strip=symbols", "src/main.rs", "-o", target, cwd=PORT / "rattle-arm64")
    return target


def rebuild(seed, work, out, native_translator):
    start = time.monotonic()
    roots = work / "roots"
    roots.mkdir()
    previous = None
    compiler = seed / "frontend"
    translator = translator_from_source(work) if native_translator else seed / "rattle-arm64"
    for generation in (1, 2):
        stage = work / f"stage{generation}"
        kit = stage / "kit"
        (kit / "obj").mkdir(parents=True)
        (stage / "modules").mkdir()
        paths = bodies(compiler, stage, roots=roots)
        print(f"stage {generation}, {len(paths)} crates, {time.monotonic()-start:.1f}s", flush=True)
        if previous:
            for suffix in ("rtb", "rti", "rtc"):
                compare(previous, stage, "*." + suffix)
        run(translator, "ir-linux", "front", stage / "modules", *paths)
        if previous:
            compare(previous, stage, "modules/*.ll")
        # Stable relative paths keep the LLVM module identifier independent
        # of the temporary directory. Limit peak memory to one module.
        for module in sorted((stage / "modules").glob("*.ll")):
            run("opt", "-passes=function(sroa,early-cse,simplifycfg)",
                module.relative_to(stage), "-o", "part.bc", cwd=stage)
            run("llc", "-O1", "-relocation-model=pic", "-filetype=obj", "part.bc",
                "-o", kit / "obj" / (module.stem + ".o"), cwd=stage)
        package(kit, translator)
        install_library(kit, stage)
        run("bash", kit / "link.sh")
        if previous:
            for pattern in ("kit/obj/*.o", "kit/runtime.o", "kit/frontend"):
                compare(previous, stage, pattern)
        compiler = kit / "frontend"
        previous = stage
        print(f"linked stage {generation}, {time.monotonic()-start:.1f}s", flush=True)
    kit.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path, help="linked Linux kit")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--rebuild-translator", action="store_true",
                        help="build the Rust translator locally instead of using the seed's")
    args = parser.parse_args()
    out = args.destination.resolve()
    if out.exists():
        parser.error("choose a new destination")
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 * 1024 * 1024, hard))
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        rebuild(args.seed.resolve(), Path(tmp), out, args.rebuild_translator)
