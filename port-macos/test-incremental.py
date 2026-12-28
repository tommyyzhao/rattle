#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check signed incremental executables after edits. Run compile.sh once to populate build/std."""
import os
from pathlib import Path
import select
import subprocess
import tempfile

here = Path(__file__).resolve().parent
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()
std = here / "build/std"
crates = "core,os,access,global,alloc,heap,std"
original = (here / "examples/replay/replay.rt").read_text()
changed = original.replace('println!("completed")', 'println!("done")')
broken = changed.replace('println!("done")', 'println!(123)')
sample = b"S1S2S3\nS1F2\nC1\n"


def edits(src):
    """Change files between rebuilds and yield the expected first line, or None on failure."""
    yield b"completed"
    yield b"completed"  # No edit.
    for source, expected in [(changed, b"done"), (broken, None), (changed, b"done"), (original, b"completed")]:
        src.write_text(source)
        yield expected

    # Module selection and timestamp rollback inspired by rattle-foundation/rattle 83d9580b3.
    folder = src.parent
    parent = folder / "inner.rt"
    children = folder / "inner"
    children.mkdir()
    alpha = children / "alpha.rt"
    bravo = children / "bravo.rt"
    alpha.write_text("pub fn value() -> u8 { 50 }")
    parent.write_text("mod alpha; pub use alpha::value;")
    src.write_text('mod inner; #[unconfined] fn main() { println!("{}", inner::value()); }')
    yield b"50"

    # Same inode, size and mtime, but the selected child does not exist yet.
    old = parent.stat()
    parent.write_text("mod bravo; pub use bravo::value;")
    os.utime(parent, ns=(old.st_atime_ns, old.st_mtime_ns))
    current = parent.stat()
    assert (current.st_ino, current.st_size, current.st_mtime_ns) == (old.st_ino, old.st_size, old.st_mtime_ns)
    yield None
    bravo.write_text("pub fn value() -> u8 { 51 }")
    yield b"51"

    parent.write_text("mod alpha; pub use alpha::value;")
    os.utime(parent, ns=(old.st_atime_ns, old.st_mtime_ns - 86400 * 10**9))
    assert parent.stat().st_mtime_ns < old.st_mtime_ns
    yield b"50"

    # An editor saves a replacement without changing the size or mtime.
    old = alpha.stat()
    replacement = children / "save"
    replacement.write_text("pub fn value() -> u8 { 55 }")
    os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
    replacement.replace(alpha)
    current = alpha.stat()
    assert current.st_ino != old.st_ino
    assert (current.st_size, current.st_mtime_ns) == (old.st_size, old.st_mtime_ns)
    yield b"55"


def run(folder, flags):
    src = folder / "replay.rt"
    exe = folder / "replay"
    clean = folder / "clean"
    args = [compiler, "build", "--unproved", "--target", "aarch64-macos", *flags,
            "--threads", "2", "--library-crates", crates, "--crate-name", "replay"]
    inputs = [f"{name}={std}/{name}.rti" for name in crates.split(",")]
    inputs.append(f"replay={src},{crates}")
    command = [*args, "--incremental", "--output", exe, *inputs]
    if flags == ["--baseline"] and "RATTLE" not in os.environ:
        command = [here / "compile.sh", "--incremental", src, exe]
    src.write_text(original)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
    ) as daemon:
        try:
            for i, first in enumerate(edits(src)):
                if i:
                    daemon.stdin.write(b"\n")
                    daemon.stdin.flush()
                assert select.select([daemon.stdout], [], [], 30)[0], "build timed out"
                status = daemon.stdout.readline()
                fresh = subprocess.run([*args, "--output", clean, *inputs], timeout=30, stderr=errors)
                if first is None:
                    assert fresh.returncode > 0, "fresh build should reject this edit"
                    assert status == b"failed\n" and not exe.exists(), status
                    continue
                assert status == b"ok\n", status
                subprocess.run(["codesign", "-v", exe], check=True)
                fresh.check_returncode()
                expected = subprocess.check_output([clean], input=sample, timeout=10)
                assert expected.splitlines()[0] == first, (i, expected)
                assert subprocess.check_output([exe], input=sample, timeout=10) == expected
            daemon.stdin.close()
            assert daemon.wait(timeout=10) == 0
            assert not list(folder.glob("*.partial"))
        except BaseException:
            daemon.kill()
            daemon.wait()
            errors.seek(0)
            print(errors.read().decode(errors="replace"))
            raise


if __name__ == "__main__":
    for flags in (["--baseline"], []):
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), flags)
        print(f"{flags or 'default'} incremental replay and module edits passed")
