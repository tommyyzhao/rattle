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


def bodies(seed, folder):
    items = {name: (root, deps) for name, root, *deps in
             map(str.split, (PORT / "seed/crates.txt").read_text().splitlines())}
    items["front"] = (HERE / "front.rt", ["core", "std", "cli", "pool", "mir_library", "link_versions"])
    seen = set()

    def build(name):
        if name in seen:
            return
        root, needs = items[name]
        for dep in needs:
            build(dep)
        if isinstance(root, str) and root.startswith("build/"):
            root = PORT / "seed/generated" / root
        common = ["--target", "x86_64-linux", "--library-crates", LIBRARY, "--crate-name", name]
        for dep in needs:
            common.extend(["--interface", folder / f"{dep}.rti",
                           "--codegen-interface", folder / f"{dep}.rtc"])
        if name != "front":
            run(seed, "interface", *common, "--output", folder / f"{name}.rti",
                "--codegen-output", folder / f"{name}.rtc", root, cwd=TREE)
        run(seed, "bodies", *common, "--output", folder / f"{name}.rtb", root, cwd=TREE)
        seen.add(name)

    build("front")
    return [folder / f"{name}.rtb" for name in sorted(seen)]


def bootstrap(seed, kit, work):
    cargo = PORT / "rattle-arm64"
    env = dict(os.environ, CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER="rust-lld",
               CARGO_PROFILE_RELEASE_STRIP="symbols")
    for args in ([], ["--target", TARGET]):
        run("cargo", "build", "--locked", "--release", "--target-dir", work / "target",
            *args, cwd=cargo, env=env)
    modules = work / "modules"
    modules.mkdir()
    paths = bodies(seed, work)
    run(work / "target/release/rattle-arm64", "ir-linux", "front", modules, *paths)
    (kit / "obj").mkdir()
    for module in sorted(modules.glob("*.ll")):
        # Keep peak memory down. The bootstrap frontend is large, and
        # mandatory inlining alone can expand a single module past 1 GiB.
        run("clang", "-target", "aarch64-unknown-linux-gnu", "-fPIC", "-O0",
            "-Xclang", "-disable-llvm-passes", "-c", module, "-o", kit / "obj" / module.with_suffix(".o").name)
    lib = kit / "lib"
    lib.mkdir()
    for name in LIBRARY.split(","):
        shutil.copyfile(work / f"{name}.rtb", lib / f"{name}.rtb")
    for name in ("core", "std"):
        for ext in ("rti", "rtc"):
            shutil.copyfile(work / f"{name}.{ext}", lib / f"{name}.{ext}")
    shutil.copy(work / "target" / TARGET / "release/rattle-arm64", kit)
    for path in ("runtime.c", "link.sh", "compile.sh"):
        shutil.copy(HERE / path, kit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    out = args.destination.resolve()
    if out.exists():
        parser.error("choose a new destination")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        kit = work / "kit"
        kit.mkdir()
        bootstrap(args.seed.resolve(), kit, work)
        kit.rename(out)
