#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pack the staged Rattle inputs needed to reproduce a Linux ARM64 CLI."""
import argparse
from pathlib import Path
import runpy
import tarfile
import tempfile

from bootstrap import HERE, PORT, TREE


def prepare_checks(source, bounded_checks):
    """Apply the paired developer changes only inside the staged tree."""
    if bounded_checks:
        for script in ("stage-check-snapshots.py", "stage-discard-mir.py"):
            runpy.run_path(str(HERE / script))["stage"](source)


def pack(destination, *, bounded_checks=False):
    # A reduced build checkout may contain the compiler but omit notices
    # outside its dependency graph. Require the distribution inputs too.
    for path in (TREE / "third_party", TREE / "library/third_party", PORT.parent / "antt/third_party"):
        if not path.is_dir():
            raise ValueError(f"missing third-party notice directory: {path}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        source = work / "source"
        runpy.run_path(str(HERE / "native-layer.py"))["stage"](source, False, cli=True)
        prepare_checks(source, bounded_checks)
        # The bundled tree is a compiler input. Omit prebuilt answers,
        # LLVM tools, foreign objects, and the code for staging a new tree.
        files = {}
        for path in (source / "rattle").rglob("*"):
            if path.is_file() and (path.suffix == ".rt" or path.name.startswith(("LICENSE", "COPYING", "NOTICE"))):
                files[path.relative_to(source)] = path
        for path in (source / "port-macos/seed/generated").rglob("*.rt"):
            files[path.relative_to(source)] = path
        for name in ("crates.txt", "logic.txt"):
            path = Path("port-macos/seed") / name
            files[path] = source / path
        for name in ("CLI.md", "NATIVE.md", "bootstrap.py", "cli-build.py", "native-build.py", "front.rt",
                     "test-schedule.py", "test-cli.py", "test-overflow.py", "prepare-library.sh", "shims.txt",
                     "standalone.py", "native_elf.py", "host_id.py", "install-cli.py", "compile-native.sh", "dev.sh", "dev-check.c", "object-cache.py",
                     "stage-check-session.py", "stage-discard-mir.py", "stage-check-snapshots.py", "test-check-edits.py", "check-session.rt", "check_session.py",
                     "test-check-session.py", "bench-projects.py", "bench-edits.py", "bench-words.py", "bench-driver.py", "invoice_workload.py", "nesting_workload.py", "fanout_workload.py", "network_workload.py", "test-check-layouts.py", "test-dev.py", "test-install-dev.py",
                     "witness.rt", "wordmath.rt", "chains.rt"):
            path = Path("port-macos/linux-arm64") / name
            files[path] = source / path
        for name in ("LICENSE", "NOTICE", "rattle/NOTICE", "antt/NOTICE.md", "antt/LICENSE"):
            files[Path(name)] = PORT.parent / name
        for package in (TREE / "compiler", TREE / "library", TREE / "third_party", PORT.parent / "antt/third_party"):
            for path in package.rglob("*"):
                if path.is_file() and path.name.startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")):
                    files[path.relative_to(PORT.parent)] = path

        def normalize(info):
            info.mtime = info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.pax_headers = {}
            info.mode = 0o755 if info.name.endswith(".sh") else 0o644
            return info

        archive = work / "rebuild.tar.xz"
        with tarfile.open(archive, "x:xz", preset=2, dereference=True) as output:
            for name, path in sorted(files.items()):
                output.add(path, str(Path("rattle-rebuild") / name), recursive=False, filter=normalize)
        archive.rename(destination)
        print(f"packed {len(files)} source and notice files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--bounded-checks", action="store_true",
                        help="stage bounded interface snapshots and skip discarded MIR serialization")
    args = parser.parse_args()
    if args.archive.exists() or args.archive.is_symlink():
        parser.error("choose a fresh output path")
    pack(args.archive.resolve(), bounded_checks=args.bounded_checks)
