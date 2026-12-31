#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build standalone or AnTT-hosted compiler images from a staged Linux ARM64 compiler tree."""
import argparse
import gzip
import resource
import runpy
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from standalone import validate
from bootstrap import ALL, BACKEND, EVERYTHING, FOUNDATIONS, FULL, HERE, TREE, LIBRARY, OPTIMIZER, build_crates, compiler_objects, run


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


def outputs(optimize, foundations):
    patterns = ["*.rti", "*.rtc", "*.object", "rattle-compiler.elf"]
    if optimize:
        patterns += ["mir/*.rtb", "bootstrap/rattle-compiler.elf",
                     "bootstrap/optimized/*.object", "bootstrap/optimized/objects",
                     "bootstrap/optimized/inputs"]
    if foundations:
        patterns += ["mir/*.rtb", "support/*.rtb", "support/*.object", "baseline.elf"]
    return patterns


def compact_stage(stage, optimize=False, foundations=False):
    """Compress comparison inputs in our private stage, keeping its CLI runnable."""
    before = after = 0
    for pattern in outputs(optimize, foundations):
        if pattern == "rattle-compiler.elf":
            continue
        for path in stage.glob(pattern):
            dest = path.with_name(path.name + ".gz")
            with path.open("rb") as source, gzip.open(dest, "xb", compresslevel=1) as target:
                shutil.copyfileobj(source, target, length=256 * 1024)
            before += path.stat().st_size
            after += dest.stat().st_size
            path.unlink()
    print(f"compressed comparison files from {before} to {after} bytes", flush=True)


def compare(a, b, optimize=False, foundations=False, compact=False):
    for pattern in outputs(optimize, foundations):
        packed = compact and pattern != "rattle-compiler.elf"
        suffix = ".gz" if packed else ""
        names = sorted(p.relative_to(b) for p in b.glob(pattern))
        prior = sorted(p.relative_to(a) for p in a.glob(pattern + suffix))
        if not names or prior != [name.with_name(name.name + suffix) for name in names]:
            raise ValueError(f"different or missing outputs for {pattern}")
        for src, name in zip(prior, names):
            with (gzip.open if packed else open)(a / src, "rb") as old, (b / name).open("rb") as new:
                while True:
                    block = old.read(256 * 1024)
                    if block != new.read(256 * 1024):
                        raise ValueError(f"different output for {name}")
                    if not block:
                        break
        print("matched", len(names), pattern, flush=True)


def rebuild(seed, host, out, generations, bootstrap, library_bodies, optimize=False, jobs=1,
            foundations=False, compact=False, *, backend=False, optimizer=False, full=False,
            all_crates=False, everything=False):
    foundations = foundations or backend or optimizer or full or all_crates or everything
    targets = EVERYTHING if everything else (
        ALL if all_crates else (FULL if full else (OPTIMIZER if optimizer else (BACKEND if backend else FOUNDATIONS))))
    shims = HERE / "shims.txt"
    if host is None:
        validate(seed.read_bytes(), shims.read_bytes())
    elif shims.read_bytes() != (host / "shims.txt").read_bytes():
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
            if host is not None:
                shutil.copy(host / "rattle-host", stage)
            shutil.copy(shims, stage)
            if foundations:
                runpy.run_path(str(HERE / "native-build.py"))["library_bodies"](seed, stage)
                inputs = compiler_objects(seed, stage, stage / "roots", objects, jobs,
                                          targets=targets)
                image.rename(stage / "baseline.elf")
                run(seed, "link", "--target", "aarch64-linux", "--library-crates", LIBRARY,
                    "--unproved", "--crate-name", "rattle", "--image", shims,
                    "--output", image, *inputs, cwd=TREE)
                image.chmod(0o644)
            if host is None:
                validate(image.read_bytes(), shims.read_bytes())
                image.chmod(0o755)
                seed = image
            else:
                seed = stage / "rattle-host"
            subprocess.check_output([seed, "--help"])
            if optimize:
                runpy.run_path(str(HERE / "native-build.py"))["library_bodies"](seed, stage)
                tune(stage, objects)
            run("sha256sum", image)
            if previous is not None:
                compare(previous, stage, optimize, foundations, compact)
                shutil.rmtree(previous)
            if compact and i + 1 < generations:
                compact_stage(stage, optimize, foundations)
            previous = stage
        if library_bodies and not optimize and not foundations:
            runpy.run_path(str(HERE / "native-build.py"))["library_bodies"](seed, previous)
        # These symlinks point into the temporary source overlay.
        shutil.rmtree(previous / "roots")
        previous.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("host", type=Path, nargs="?", help="build_host.py output (omit for --standalone)")
    parser.add_argument("--standalone", action="store_true",
                        help="execute the compiler ELF directly, without loading any AnTT host")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--bootstrap", action="store_true", help="start from a freestanding seed")
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--library-bodies", action="store_true", help="generate MIR for release builds")
    parser.add_argument("--compact", action="store_true",
                        help="compress intermediate comparison files between generations")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--optimize-compiler", action="store_true",
                       help="use an O3-capable CLI seed for the library and shared compiler crates")
    modes.add_argument("--optimize-backend", action="store_true",
                       help="also optimize MIR, backend and linker dependencies")
    modes.add_argument("--optimize-optimizer", action="store_true",
                       help="also optimize hot optimizer, encoder and frontend dependencies")
    modes.add_argument("--optimize-full", action="store_true",
                       help="also optimize the full -O3 middle-end and backend pipeline")
    modes.add_argument("--optimize-all", action="store_true",
                       help="optimize all 192 non-prover compiler crates (objects and cli)")
    modes.add_argument("--optimize-everything", action="store_true",
                       help="optimize all 211 compiler crates (including assembled, prover and rattle CLI)")
    parser.add_argument("--optimize-library", action="store_true",
                        help="relink each CLI with an optimized standard library and compare both images")
    parser.add_argument("-j", "--jobs", type=int, default=1,
                        help="maximum independent compiler processes, each with its own address space")
    args = parser.parse_args()
    if args.standalone != (args.host is None):
        parser.error("supply a host directory or use --standalone")
    if args.standalone and (args.bootstrap or args.optimize_library):
        parser.error("standalone mode requires a direct CLI seed and supports --optimize-compiler")
    if args.bootstrap and (args.optimize_compiler or args.optimize_backend or args.optimize_optimizer or args.optimize_full or args.optimize_all or args.optimize_everything):
        parser.error("compiler optimization needs a CLI seed with AnTT image linking")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.generations < 1 or args.destination.exists() or args.destination.is_symlink():
        parser.error("choose a positive generation count and an unused destination")
    rebuild(args.seed.resolve(), args.host.resolve() if args.host else None, args.destination.resolve(),
            args.generations, args.bootstrap, args.library_bodies, args.optimize_library, args.jobs,
            args.optimize_compiler, args.compact, backend=args.optimize_backend, optimizer=args.optimize_optimizer,
            full=args.optimize_full, all_crates=args.optimize_all, everything=args.optimize_everything)
