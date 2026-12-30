#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rebuild the freestanding Rattle compiler using only Rattle for code generation and linking."""
from pathlib import Path
import argparse
import resource
import subprocess
import time

from bootstrap import build_crates, crates, LIBRARY, HERE, TREE, run


def link(compiler, name, binary, inputs):
    run(compiler, "link", "--target", "aarch64-linux", "--library-crates", LIBRARY,
        "--crate-name", name, "--unproved", "--output", binary, *inputs, cwd=TREE)


def application(compiler, folder, source, binary):
    name = source.stem
    args = ["--target", "aarch64-linux", "--library-crates", LIBRARY,
            "--crate-name", name, "--checks", name, "--lossy-casts", name]
    for dep in ("core", "std"):
        args.extend(["--interface", folder / f"{dep}.rti", "--codegen-interface", folder / f"{dep}.rtc"])
    obj = binary.with_suffix(".object")
    run(compiler, "object", "--baseline", *args, "--output", obj, source, cwd=TREE)
    link(compiler, name, binary, [folder / f"{n}.object" for n in LIBRARY.split(",")] + [obj])


def library_bodies(compiler, stage):
    # The joint object step already produced all library interfaces. Use
    # the same compiler and those exact files for the release inputs.
    mir = stage / "mir"
    mir.mkdir()
    manifest = crates()
    for name in LIBRARY.split(","):
        root, deps = manifest[name]
        args = ["--target", "aarch64-linux", "--library-crates", LIBRARY, "--crate-name", name]
        for dep in deps:
            args.extend(["--interface", stage / f"{dep}.rti", "--codegen-interface", stage / f"{dep}.rtc"])
        run(compiler, "bodies", *args, "--output", mir / f"{name}.rtb", root, cwd=TREE)


def tune(stage, objects):
    # First link a compiler runnable with the baseline library. Regenerate
    # the optimized library from this stage alone, then replace just those
    # seven objects in the link. Keep both links for the fixed-point test.
    run("bash", HERE / "prepare-library.sh", stage)
    libraries = set(LIBRARY.split(","))
    inputs = [stage / "optimized" / path.name if path.stem in libraries else path for path in objects]
    link(stage / "front", "front", stage / "tuned", inputs)
    (stage / "front").rename(stage / "bootstrap")
    (stage / "tuned").rename(stage / "front")
    # The kit binds its inputs to the compiler it actually distributes.
    # Preserve the original compiler digest for the bootstrap comparison.
    manifest = stage / "optimized/inputs"
    first, rest = manifest.read_bytes().split(b"\n", 1)
    (stage / "bootstrap.sha256").write_bytes(first.split()[0] + b"  bootstrap\n")
    manifest.write_bytes(subprocess.check_output(["sha256sum", "front"], cwd=stage) + rest)
    run("sha256sum", "--quiet", "-c", "bootstrap.sha256", "optimized/inputs", cwd=stage)


def rebuild(seed, out, count, smoke, split, optimize_library):
    roots = out / "roots"
    roots.mkdir(parents=True)
    for i in range(1, count + 1):
        start = time.monotonic()
        stage = out / f"stage{i}"
        stage.mkdir()
        objects = build_crates(seed, stage, roots=roots, native=True, library=smoke, bundle=not split)
        if not smoke:
            link(seed, "front", stage / "front", objects)
        print(f"linked {len(objects)} objects in {time.monotonic()-start:.1f}s", flush=True)
        optimized = not smoke and "objects" in crates()["front"][1]
        if optimized:
            library_bodies(seed, stage)
            if optimize_library:
                tune(stage, objects)
                print(f"relinked stage {i} in {time.monotonic()-start:.1f}s total", flush=True)
        if not smoke:
            seed = stage / "front"
        application(seed, stage, HERE / "system.rt", stage / "system")
        application(seed, stage, HERE / "atomics.rt", stage / "atomics")
        if i > 1:
            previous = out / f"stage{i-1}"
            patterns = ["*.rti", "*.rtc", "*.object", "front", "system", "atomics"]
            if optimized:
                patterns.append("mir/*.rtb")
            if optimize_library:
                patterns.extend(["bootstrap", "bootstrap.sha256", "optimized/*.object",
                                 "optimized/inputs", "optimized/objects"])
            for pattern in patterns:
                names = sorted(f.relative_to(stage) for f in stage.glob(pattern))
                if not names or names != sorted(f.relative_to(previous) for f in previous.glob(pattern)):
                    raise ValueError(f"file sets differ for {pattern}")
                for name in names:
                    run("cmp", previous / name, stage / name)
                print(f"matched {len(names)} {pattern}", flush=True)
        sample = stage / "sample file"
        sample.write_text("rattle")
        answer = subprocess.check_output([stage / "system", sample, "42"])
        if answer != f"rattle 6 {(69999 ^ 42) + 42}\n".encode():
            raise ValueError(f"runtime probe failed: {answer!r}")
        print(f"stage {i} runtime probe passed", flush=True)
        run(stage / "atomics")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--split", action="store_true", help="use separate interface and object steps")
    parser.add_argument("--optimize-library", action="store_true",
                        help="rebuild and relink with the optimized library in each generation")
    parser.add_argument("--generations", type=int, default=2)
    args = parser.parse_args()
    if args.optimize_library and (args.smoke or "objects" not in crates()["front"][1]):
        parser.error("--optimize-library requires a full optimizer tree")
    if args.generations < 1 or args.destination.exists():
        parser.error("choose a positive generation count and an unused destination")
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 * 1024 * 1024, hard))
    rebuild(args.compiler.resolve(), args.destination.resolve(), 1 if args.smoke else args.generations, args.smoke, args.split,
            args.optimize_library)
