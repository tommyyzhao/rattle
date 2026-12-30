#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build one AnTT-hosted CLI image from a staged Linux ARM64 compiler tree."""
import argparse
import resource
import runpy
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from bootstrap import HERE, TREE, LIBRARY, build_crates, run


def build(seed, work, bootstrap, jobs):
    roots = work / "roots"
    roots.mkdir()
    start = time.monotonic()
    files = build_crates(seed, work, roots=roots, native=True, bundle=True, cli=True, jobs=jobs)
    print(f"built {len(files)} objects in {time.monotonic() - start:.1f}s", flush=True)
    common = ["link", "--target", "aarch64-linux", "--library-crates", LIBRARY, "--unproved"]
    # The original freestanding seed cannot resolve foreign calls. Build
    # the staged freestanding linker first, using the shared dependencies.
    if bootstrap:
        front = work / "front"
        run(seed, *common, "--crate-name", "front", "--output", front,
            *files[:files.index(work / "front.object") + 1], cwd=TREE)
        seed = front
    objects = [file for file in files if file.name != "front.object"]
    image = work / "rattle-compiler.elf"
    run(seed, *common, "--crate-name", "rattle", "--image", HERE / "shims.txt",
        "--output", image, *objects, cwd=TREE)
    image.chmod(0o644)
    print(f"linked {len(objects)} objects in {time.monotonic() - start:.1f}s total", flush=True)
    return image, objects


def tune(stage, objects):
    # Optimize from this generation's MIR with its own bootstrap image.
    # Keep the original manifest valid by preserving that image separately.
    bootstrap = stage / "bootstrap"
    bootstrap.mkdir()
    for name in ("rattle-host", "rattle-compiler.elf"):
        (stage / name).rename(bootstrap / name)
    (bootstrap / "front").symlink_to("rattle-host")
    (bootstrap / "mir").symlink_to("../mir")
    run("bash", HERE / "prepare-library.sh", bootstrap)
    optimized = bootstrap / "optimized"
    library = set(LIBRARY.split(","))
    inputs = [optimized / p.name if p.stem in library else p for p in objects]
    image = stage / "rattle-compiler.elf"
    run(bootstrap / "rattle-host", "link", "--target", "aarch64-linux",
        "--library-crates", LIBRARY, "--unproved", "--crate-name", "rattle",
        "--image", HERE / "shims.txt", "--output", image, *inputs, cwd=TREE)
    image.chmod(0o644)
    shutil.copy(bootstrap / "rattle-host", stage)
    run(stage / "rattle-host", "--version")


def compare(a, b, optimize=False):
    patterns = ["*.rti", "*.rtc", "*.object", "rattle-compiler.elf"]
    if optimize:
        patterns += ["mir/*.rtb", "bootstrap/rattle-compiler.elf",
                     "bootstrap/optimized/*.object", "bootstrap/optimized/objects",
                     "bootstrap/optimized/inputs"]
    for pattern in patterns:
        names = sorted(p.relative_to(a) for p in a.glob(pattern))
        if not names or names != sorted(p.relative_to(b) for p in b.glob(pattern)):
            raise ValueError(f"different or missing outputs for {pattern}")
        for name in names:
            run("cmp", a / name, b / name)
        print("matched", len(names), pattern, flush=True)


def rebuild(seed, host, out, generations, bootstrap, library_bodies, optimize=False, jobs=1):
    shims = HERE / "shims.txt"
    if shims.read_bytes() != (host / "shims.txt").read_bytes():
        raise ValueError("different AnTT interfaces in source tree and host")
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        parent = Path(tmp)
        previous = None
        for i in range(generations):
            stage = parent / f"stage{i + 1}"
            stage.mkdir()
            image, objects = build(seed, stage, bootstrap and i == 0, jobs)
            shutil.copy(host / "rattle-host", stage)
            shutil.copy(shims, stage)
            seed = stage / "rattle-host"
            subprocess.check_output([seed, "--help"])
            if optimize:
                runpy.run_path(str(HERE / "native-build.py"))["library_bodies"](seed, stage)
                tune(stage, objects)
            run("sha256sum", image)
            if previous is not None:
                compare(previous, stage, optimize)
                shutil.rmtree(previous)
            previous = stage
        if library_bodies and not optimize:
            runpy.run_path(str(HERE / "native-build.py"))["library_bodies"](seed, previous)
        # These symlinks point into the temporary source overlay.
        shutil.rmtree(previous / "roots")
        previous.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("host", type=Path, help="build_host.py output")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--bootstrap", action="store_true", help="start from a freestanding seed")
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--library-bodies", action="store_true", help="generate MIR for release builds")
    parser.add_argument("--optimize-library", action="store_true",
                        help="relink each CLI with an optimized standard library and compare both images")
    parser.add_argument("-j", "--jobs", type=int, default=1,
                        help="maximum independent compiler processes, each with its own AnTT host")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.generations < 1 or args.destination.exists() or args.destination.is_symlink():
        parser.error("choose a positive generation count and an unused destination")
    rebuild(args.seed.resolve(), args.host.resolve(), args.destination.resolve(),
            args.generations, args.bootstrap, args.library_bodies, args.optimize_library, args.jobs)
