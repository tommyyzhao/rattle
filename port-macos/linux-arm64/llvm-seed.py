#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build an optional optimized stage-zero compiler directly on ARM64 Linux."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import resource
import shutil
import tempfile

from bootstrap import HERE, build_crates, crates, run


def emit(seed, translator, modules, jobs, cli=False):
    if "objects" not in crates()["front"][1]:
        raise ValueError("stage the --optimizer tree first")
    if cli and not (HERE / "shims.txt").is_file():
        raise ValueError("stage the --cli tree first")
    with tempfile.TemporaryDirectory(dir=modules.parent) as tmp:
        work = Path(tmp)
        roots = work / "roots"
        roots.mkdir()
        inputs = build_crates(seed, work, roots=roots, jobs=jobs, cli=cli)
        if cli:
            inputs = [p for p in inputs if p.stem != "front"]
        output = work / "modules"
        output.mkdir()
        run(translator, "ir-linux", "rattle" if cli else "front", output, *inputs)
        print(f"{len(inputs)} Rattle crates translated", flush=True)
        output.rename(modules)


def link(modules, destination, jobs, shims=None):
    extra = []
    if shims is not None:
        extra = ["--shims", shims.resolve(strict=True)]
    sources = sorted(modules.glob("*.ll"))
    if not sources or [p.name for p in sources] != [f"{i:03}.ll" for i in range(len(sources))]:
        raise ValueError("expected consecutive numbered modules")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)
        objects = stage / "obj"
        objects.mkdir()

        def generate(source):
            bc = stage / (source.stem + ".bc")
            run("opt", "-passes=default<O1>", source, "-o", bc)
            run("llc", "-O1", "-relocation-model=pic", "-filetype=obj", bc, "-o", objects / (source.stem + ".o"))
            bc.unlink()
            print(f"compiled {source.name}", flush=True)

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(generate, sources))
        for name in ("link.sh", "runtime.c"):
            shutil.copyfile(HERE / name, stage / name)
        run("bash", stage / "link.sh", "--native", *extra)
        (stage / "frontend").rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", "--jobs", type=int, default=1)
    actions = parser.add_subparsers(dest="action", required=True)
    ir = actions.add_parser("emit")
    ir.add_argument("--cli", action="store_true", help="emit the full CLI instead of front")
    ir.add_argument("seed", type=Path)
    ir.add_argument("translator", type=Path)
    ir.add_argument("destination", type=Path)
    build = actions.add_parser("link")
    build.add_argument("--shims", type=Path, help="link the full CLI with the AnTT static archive")
    build.add_argument("modules", type=Path)
    build.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.jobs < 1 or args.destination.exists() or args.destination.is_symlink():
        parser.error("choose a positive job count and a new destination")
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
    if args.action == "emit":
        emit(args.seed.resolve(), args.translator.resolve(), args.destination.resolve(), args.jobs, args.cli)
    else:
        link(args.modules.resolve(), args.destination.resolve(), args.jobs, args.shims)
