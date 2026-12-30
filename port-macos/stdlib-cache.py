#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare compile.sh's library and leave a shared lock on its open fd 9."""
import fcntl
import hashlib
import os
import sys

cache, compiler = sys.argv[1:3]
common = sys.argv[3:]
crates = common[common.index("--library-crates") + 1].split(",")
manifest = "../../../seed/crates.txt"


def stamp(path):
    return metadata(os.stat(path))


def metadata(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def digest(rows):
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def sources(folder, ancestors):
    # is_dir() follows the layer's file links. Keep the DirEntry so stat()
    # reuses that lookup, including for links to sources outside the tree.
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir():
                info = entry.stat()
                key = info.st_dev, info.st_ino
                if key in ancestors:
                    raise OSError(f"library directory cycle at {entry.path}")
                yield from sources(entry.path, ancestors | {key})
            elif entry.name.endswith((".rt", ".rs")):
                yield entry.path, metadata(entry.stat())


def inputs():
    root = os.stat("library")
    files = sorted(sources("library", {(root.st_dev, root.st_ino)}))
    # @executable_path follows the real compiler, even through a symlink.
    try:
        checker = stamp(os.path.join(os.path.dirname(os.path.realpath(compiler)), "libantt_link.dylib"))
    except FileNotFoundError:
        checker = None  # Standalone compiler.
    return digest((common, stamp(__file__), stamp(compiler), checker, stamp(manifest), files))


def outputs(folder):
    return digest([stamp(os.path.join(folder, f"{name}.{ext}")) for name in crates
                   for ext in ("rti", "rtc", "rtb", "rtg", "rto")])


def matches(key):
    try:
        with open(os.path.join(cache, "stamp"), "rb") as saved:
            return saved.read() == (key + outputs(cache)).encode()
    except FileNotFoundError:
        return False


def precompile(folder):
    import subprocess
    from pathlib import Path
    for line in Path(manifest).read_text().splitlines():
        name, root, *needs = line.split()
        if name not in crates:
            continue
        args = [*common, "--crate-name", name]
        for dep in needs:
            args.extend(["--interface", folder / f"{dep}.rti",
                         "--codegen-interface", folder / f"{dep}.rtc"])

        def run(step, ext, *options):
            result = subprocess.run([compiler, step, *args, "--output", folder / f"{name}.{ext}",
                                     *options, root])
            if result.returncode:
                sys.exit(result.returncode if result.returncode > 0 else 1)

        run("interface", "rti", "--codegen-output", folder / f"{name}.rtc")
        run("bodies", "rtb", "--export-output", folder / f"{name}.rtg")
        run("object", "rto", "--baseline")


def prepare():
    fcntl.flock(9, fcntl.LOCK_SH)
    if matches(inputs()):
        return
    # Another builder can win the lock while we switch modes.
    fcntl.flock(9, fcntl.LOCK_EX)
    key = inputs()
    if not matches(key):
        # Keep filesystem helpers and process startup off the cache-hit path.
        import tempfile
        from pathlib import Path
        target = Path(cache)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix="std.") as tmp:
            new, old = Path(tmp) / "new", Path(tmp) / "old"
            new.mkdir()
            precompile(new)
            if inputs() != key:
                sys.exit("standard library inputs changed during build, retry")
            (new / "stamp").write_text(key + outputs(new))
            if target.exists():
                target.rename(old)
            try:
                new.rename(target)
            except OSError:
                if old.exists():
                    old.rename(target)
                raise
    fcntl.flock(9, fcntl.LOCK_SH)
    if not matches(inputs()):
        sys.exit("standard library changed before use, retry")


try:
    prepare()
except OSError as error:
    sys.exit(f"cannot prepare standard library: {error}")
