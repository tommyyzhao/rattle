#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the Linux AArch64 bootstrap kit with a seed Rattle, Rust and Clang."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PORT = HERE.parent
TREE = PORT.parent / "rattle"
LIBRARY = "core,os,access,heap,global,alloc,std"
TARGET = "aarch64-unknown-linux-musl"


def run(*args, **opts):
    subprocess.run(args, check=True, **opts)


def source_root(name, root, roots):
    if isinstance(root, str) and root.startswith("build/"):
        root = PORT / "seed/generated" / root
        # Keep generated paths independent of the worker's checkout.
        if roots is not None:
            root = Path(os.path.relpath(root, TREE))
    return native_root(name, root, roots) if roots is not None else root


# The ARM64 encoder and optimizer reinterpret low bits with 'as'. Apply
# the same policy when generating baseline code and optimizing from MIR.
LOSSY = ("x64_encode", "simplify", "vector")


def native_root(name, root, roots):
    # Stage zero must still parse on seeds that predate aarch64-linux.
    # Extend only the port's three-platform compiler roots and front.rt.
    # Both generations use the same files. No application goes through here.
    path = TREE / root
    text = path.read_text()
    old = '#![targets("x86_64-linux", "x86_64-windows", "aarch64-macos")]'
    if name == "front":
        old = '#![targets("x86_64-linux")]'
    if old not in text.splitlines():
        return root
    dest = roots / name / path.name
    if not dest.exists():
        dest.parent.mkdir()
        dest.write_text(text.replace(old, old[:-2] + ', "aarch64-linux")]', 1))
        if name != "front":
            for sibling in path.parent.iterdir():
                if sibling != path:
                    (dest.parent / sibling.name).symlink_to(sibling)
    return dest


def crates():
    items = {name: (root, deps) for name, root, *deps in
             map(str.split, (PORT / "seed/crates.txt").read_text().splitlines())}
    items["front"] = (HERE / "front.rt", ["core", "std", "cli", "pool", "mir_library", "link_versions"])
    return items


def schedule(dependencies, build, jobs):
    """Compile ready crates, preserving the caller's order for the final link."""
    if jobs < 1:
        raise ValueError("expected a positive job count")
    if jobs == 1:
        for name in dependencies:
            build(name)
        return
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from graphlib import TopologicalSorter

    graph = TopologicalSorter(dependencies)
    graph.prepare()
    active = {}
    ready = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        while graph.is_active():
            ready.extend(graph.get_ready())
            while ready and len(active) < jobs:
                name = ready.pop(0)
                active[pool.submit(build, name)] = name
            finished, _ = wait(active, return_when=FIRST_COMPLETED)
            for task in finished:
                task.result()
                graph.done(active.pop(task))


def build_crates(seed, folder, *, roots=None, library=False, native=False, bundle=False, cli=False, jobs=1):
    items = crates()
    order = {}
    visiting = set()

    def visit(name):
        if name in order:
            return
        if name in visiting:
            raise ValueError(f"cyclic dependency at {name}")
        visiting.add(name)
        for dep in items[name][1]:
            visit(dep)
        visiting.remove(name)
        order[name] = items[name][1]

    visit("std" if library else "front")
    if cli:
        visit("rattle")

    def build(name):
        root, needs = items[name]
        root = source_root(name, root, roots)
        target = "aarch64-linux" if library or roots is not None else "x86_64-linux"
        common = ["--target", target, "--library-crates", LIBRARY, "--crate-name", name]
        if name in LOSSY:
            common.extend(["--lossy-casts", name])
        for dep in needs:
            common.extend(["--interface", folder / f"{dep}.rti",
                           "--codegen-interface", folder / f"{dep}.rtc"])
        if name not in ("front", "rattle") and not bundle:
            run(seed, "interface", *common, "--output", folder / f"{name}.rti",
                "--codegen-output", folder / f"{name}.rtc", root, cwd=TREE)
        if native:
            if name not in ("front", "rattle") and bundle:
                common.extend(["--codegen-output", folder / f"{name}.rtc"])
            output = folder / f"{name}.object"
            print(f"object {name}", flush=True)
            run(seed, "object", *common, "--baseline", "--output", output, root, cwd=TREE)
        else:
            run(seed, "bodies", *common, "--output", folder / f"{name}.rtb", root, cwd=TREE)
    schedule(order, build, jobs)
    if native:
        return [folder / f"{name}.object" for name in order]
    return [folder / f"{name}.rtb" for name in sorted(order)]


# These crates are shared by parsing, serialization, MIR construction and
# linking. Include their *entire* dependency closure. A baseline object
# cannot supply the bodies version read by an optimized dependent crate.
FOUNDATIONS = ("encoding", "object", "parallel", "syntax", "types")


# The ARM64 overlay supplies the implementation of several historically
# x64-named crates. Keep the smaller profile for low-memory builders.
BACKEND = FOUNDATIONS + (
    "mir", "layout", "link", "link_prune", "assembler", "sparse_file",
    "files", "mid", "wide_low", "equation", "x64_asm",
)

# Add hot optimizer, register allocation, encoding and frontend crates.
OPTIMIZER = BACKEND + (
    "support", "mid_func", "mid_flow", "low_func", "equation_func",
    "block_order", "x64_encode", "register_alloc", "x64_assemble", "tails",
    "lower", "typeck", "borrowck", "resolve", "elaborate", "traits",
)

# Add the entire -O3 middle-end and backend pipeline.
FULL = OPTIMIZER + (
    "x64_machine", "x64_layout", "select_base", "expand", "loops", "vector",
    "simplify", "share", "columns", "x64_double", "x64_select", "o3_emit",
    "o3_passes", "o3_pipeline", "to_mid",
)

# Optimize the entire non-prover compiler (192 transitive crates).
ALL = FULL + ("objects", "cli")

# Optimize all 211 compiler crates including assembled, prover and rattle CLI.
EVERYTHING = ("rattle",)


def compiler_objects(seed, stage, roots, objects, jobs=1, *, targets=FOUNDATIONS):
    # All interfaces and baseline objects exist before this phase. Each
    # optimizer reads transitive MIR, never another optimizer's object.
    manifest = crates()
    folder = stage / "support"
    folder.mkdir()
    library = set(LIBRARY.split(","))
    paths = {obj.stem: obj for obj in objects}
    common = ["--target", "aarch64-linux", "--library-crates", LIBRARY]
    graph = {}
    closure = {}
    visiting = set()

    def visit(name):
        if name in closure:
            return closure[name]
        if name in visiting:
            raise ValueError(f"cyclic dependency at {name}")
        if name not in paths:
            raise ValueError(f"compiler lacks a required object for {name}")
        visiting.add(name)
        inputs = {}
        for dep in manifest[name][1]:
            inputs.update(visit(dep))
        visiting.remove(name)
        if name not in library:
            graph["bodies", name] = []
        inputs[name] = (stage / "mir" if name in library else folder) / f"{name}.rtb"
        graph["object", name] = [("bodies", dep) for dep in inputs if dep not in library]
        paths[name] = folder / f"{name}.object"
        closure[name] = inputs
        return inputs

    for name in targets:
        visit(name)

    def build(task):
        mode, name = task
        inputs = closure[name]
        args = [*common, "--crate-name", name]
        if mode == "bodies":
            root, deps = manifest[name]
            if name in LOSSY:
                args.extend(["--lossy-casts", name])
            for dep in deps:
                args.extend(["--interface", stage / f"{dep}.rti",
                             "--codegen-interface", stage / f"{dep}.rtc"])
            run(seed, mode, *args, "--output", inputs[name], source_root(name, root, roots), cwd=TREE)
        else:
            print(f"optimizing compiler dependency {name}", flush=True)
            run(seed, mode, *args, "-O3", "--output", paths[name], inputs[name],
                *(path for dep, path in inputs.items() if dep != name), cwd=TREE)

    schedule(graph, build, jobs)
    return [paths[obj.stem] for obj in objects]


def bodies(seed, folder, *, roots=None, library=False):
    return build_crates(seed, folder, roots=roots, library=library)


def bootstrap(seed, kit, work, *, native=False):
    cargo = PORT / "rattle-arm64"
    env = dict(os.environ, CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER="rust-lld",
               CARGO_PROFILE_RELEASE_STRIP="symbols")
    for args in ([[]] if native else [[], ["--target", TARGET]]):
        run("cargo", "build", "--locked", "--release", "--target-dir", work / "target",
            *args, cwd=cargo, env=env)
    modules = work / "modules"
    modules.mkdir()
    paths = bodies(seed, work)
    run(work / "target/release/rattle-arm64", "ir-linux", "front", modules, *paths)
    (kit / "obj").mkdir()
    for module in sorted(modules.glob("*.ll")):
        run("clang", "-target", "aarch64-unknown-linux-gnu", "-fPIC", "-O1",
            "-c", module, "-o", kit / "obj" / module.with_suffix(".o").name)
    if native:
        for name in ("link.sh", "runtime.c"):
            shutil.copy(HERE / name, kit)
    else:
        package(kit, work / "target" / TARGET / "release/rattle-arm64")
        seed_library(kit)


def seed_library(kit):
    # The seed cannot target ARM Linux. Ship the seven library crates so
    # the new frontend can build its own target-specific interfaces and MIR.
    src = kit / "source"
    for name in LIBRARY.split(","):
        path = Path("library") / name / "src"
        shutil.copytree(TREE / path, src / "rattle" / path)
    (src / "port-macos/seed").mkdir(parents=True)
    shutil.copy(PORT / "seed/crates.txt", src / "port-macos/seed")
    (src / "port-macos/linux-arm64").mkdir()
    shutil.copy(HERE / "bootstrap.py", src / "port-macos/linux-arm64")


def install_library(kit, work):
    lib = kit / "lib"
    lib.mkdir()
    for name in LIBRARY.split(","):
        shutil.copyfile(work / f"{name}.rtb", lib / f"{name}.rtb")
    for name in ("core", "std"):
        for ext in ("rti", "rtc"):
            shutil.copyfile(work / f"{name}.{ext}", lib / f"{name}.{ext}")


def package(kit, translator):
    shutil.copy(translator, kit)
    for path in ("runtime.c", "link.sh", "compile.sh", "backend.sh", "object-cache.py"):
        shutil.copy(HERE / path, kit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--native", action="store_true",
                        help="build only the initial compiler for a native-layer.py tree")
    args = parser.parse_args()
    if args.native and "steps::linux_bundle" not in (HERE / "front.rt").read_text():
        parser.error("--native requires the staged source tree")
    out = args.destination.resolve()
    if out.exists():
        parser.error("choose a new destination")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        kit = work / "kit"
        kit.mkdir()
        bootstrap(args.seed.resolve(), kit, work, native=args.native)
        kit.rename(out)
