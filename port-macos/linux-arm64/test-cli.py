#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the Linux compiler/AnTT boundary with a built CLI and library."""
import argparse
from pathlib import Path
import resource
import shutil
import subprocess
import tempfile

LIBRARY = "core,os,access,heap,global,alloc,std"


def reject(command, expected, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=120)
    if not result.returncode or expected not in result.stderr:
        raise ValueError((result.returncode, expected, result.stderr[-1000:]))
    if (cwd / "output").exists():
        raise ValueError("rejected command left an output")
    print("rejected:", expected, flush=True)


def test(kit, library, tmp):
    compiler = kit / "rattle-host"
    direct = not compiler.exists() and not compiler.is_symlink()
    if direct:
        compiler = kit / "rattle-compiler.elf"
        if (kit / "front").exists() and not (kit / "front").samefile(compiler):
            raise ValueError("front does not point to the direct compiler")
        if subprocess.check_output([compiler, "--print", "target-list"], env={}) != b"aarch64-linux\n":
            raise ValueError("empty environment startup failed")
    target = subprocess.check_output([compiler, "--print", "target-list"])
    if target != b"aarch64-linux\n":
        raise ValueError(target)
    standalone = compiler.resolve().name == "llvm-cli"
    if standalone:
        if (kit / "rattle-compiler.elf").exists() or (kit / "shims.txt").exists():
            raise ValueError("mixed compiler layouts")
        if not (kit / "front").samefile(compiler):
            raise ValueError("front does not point to the standalone CLI")
    args = ["--library-crates", LIBRARY, "--crate-name", "rattle", "--output", "output"]
    reject([compiler, "build", "--unproved", "--incremental", *args, "rattle=main.rt"],
           "incremental and dev builds are not supported", tmp)
    if (kit / "optimized").is_dir():
        # A truncated but otherwise valid manifest passes sha256sum -c.
        # Check in a private directory without modifying the installed kit.
        private = tmp / "kit"
        private.mkdir()
        shutil.copy(kit / "compile-native.sh", private)
        for name in ("front", "mir") if standalone else ("front", "mir", "rattle-compiler.elf"):
            (private / name).symlink_to(kit / name)
        optimized = private / "optimized"
        optimized.mkdir()
        for path in (kit / "optimized").glob("*.object"):
            (optimized / path.name).symlink_to(path)
        build = [private / "compile-native.sh", "--mixed", kit / "witness.rt", "output"]
        for name, expected in (("inputs", "does not match its compiler image"),
                               ("objects", "library object mismatch")):
            manifest = (kit / "optimized" / name).read_bytes()
            (optimized / name).write_bytes(b"".join(manifest.splitlines(True)[:-1]))
            reject(build, expected, tmp)
            (optimized / name).write_bytes(manifest)
    if standalone:
        return
    shims = (kit / "shims.txt").read_bytes()
    names = shims.splitlines(keepends=True)
    if len(names) != 144 or len(set(names)) != 144:
        raise ValueError("unexpected AnTT imports")
    objects = [library / (name + ".object") for name in LIBRARY.split(",")]
    link = [compiler, "link", "--unproved", *args, "--image", "imports", *objects]
    for lines in (names[:-1], [names[1], names[0], *names[2:]], names + [names[0]]):
        (tmp / "imports").write_bytes(b"".join(lines))
        reject(link, "mismatched native AnTT shim table", tmp)
    reject([*link, "--threads", "2"], "the AnTT host requires one thread", tmp)
    if direct:
        if not compiler.read_bytes().endswith(shims):
            raise ValueError("wrong shim trailer")
        return
    # Replace just the ABI trailer of a private copy. The host must refuse
    # the image even for --help, before it executes any Rattle instruction.
    shutil.copy(compiler, tmp)
    image = tmp / "rattle-compiler.elf"
    shutil.copyfile(kit / image.name, image)
    image.chmod(0o600)
    with image.open("r+b") as file:
        file.seek(-len(shims), 2)
        if file.read() != shims:
            raise ValueError("bad trailer in test input")
        file.seek(-len(shims), 2)
        file.write(names[1] + names[0])
    reject([tmp / compiler.name, "--help"], "incompatible Rattle compiler / AnTT host", tmp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--library", type=Path)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
    with tempfile.TemporaryDirectory() as tmp:
        test(args.kit.resolve(), (args.library or args.kit).resolve(), Path(tmp))
