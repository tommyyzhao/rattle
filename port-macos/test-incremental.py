#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check signed incremental executables after edits. Run compile.sh once to populate build/std."""
import os
from pathlib import Path
import select
import subprocess
import tempfile

if not __debug__:
    raise SystemExit("Run this test with Python assertions enabled")

here = Path(__file__).resolve().parent
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()
std = here / "build/std"
crates = "core,os,access,global,alloc,heap,std"
original = (here / "examples/replay/replay.rt").read_text()
completion = 'out.push_str("completed")'
assert original.count(completion) == 1, "update the replay edit fixture"
changed = original.replace(completion, 'out.push_str("done")')
broken = original.replace(completion, 'out.push_str(123)')
sample = b"S1S2S3\nS1F2\nC1\n"


def overwrite_preserving_metadata(path, text):
    """Keep the file identity, length and modification time fixed across an edit."""
    old = path.stat()
    path.write_text(text)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    current = path.stat()
    assert (current.st_ino, current.st_size, current.st_mtime_ns) == (old.st_ino, old.st_size, old.st_mtime_ns)


def edits(src):
    """Change files between rebuilds and yield the expected first line, or None on failure."""
    yield b"completed"
    yield b"completed"  # No edit.

    # A successful rebuild must also restore a lost or replaced executable.
    exe = src.with_suffix("")
    exe.unlink()
    yield b"completed"
    old = exe.stat()
    exe.write_bytes(b"x" * old.st_size)
    os.utime(exe, ns=(old.st_atime_ns, old.st_mtime_ns))
    current = exe.stat()
    assert (current.st_ino, current.st_size, current.st_mtime_ns) == (old.st_ino, old.st_size, old.st_mtime_ns)
    yield b"completed"
    exe.chmod(0o600)
    yield b"completed"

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
    overwrite_preserving_metadata(parent, "mod bravo; pub use bravo::value;")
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

    # Switch between identical exports. Only the next edit reveals whether
    # the daemon now follows bravo. A broken, unselected alpha must be ignored.
    bravo.write_bytes(alpha.read_bytes())
    yield b"55"
    overwrite_preserving_metadata(parent, "mod bravo; pub use bravo::value;")
    yield b"55"
    overwrite_preserving_metadata(bravo, "pub fn value() -> u8 { 56 }")
    yield b"56"
    alpha.write_text("pub fn value() -> u8 { false }")
    yield b"56"

    # Rename the selected file without changing its bytes. A failed edit at
    # the new path must withdraw the executable even if repair restores 56.
    gamma = children / "gamma.rt"
    bravo.rename(gamma)
    overwrite_preserving_metadata(parent, "mod gamma; pub use gamma::value;")
    yield b"56"
    overwrite_preserving_metadata(gamma, "pub fn value() -> u8 { () }")
    yield None
    overwrite_preserving_metadata(gamma, "pub fn value() -> u8 { 56 }")
    yield b"56"

    # Keep the value once more while adding a level to the dependency tree.
    leaf = children / "gamma" / "leaf.rt"
    leaf.parent.mkdir()
    leaf.write_bytes(gamma.read_bytes())
    gamma.write_text("mod leaf; pub use leaf::value;")
    yield b"56"
    overwrite_preserving_metadata(leaf, "pub fn value() -> u8 { 57 }")
    yield b"57"


# Inspired by DeeStiz/rattle-macos 380ea295e. Two values suit the same
# key. Sequential fills should both return the first installed value.
memo_client = """
use memo::{Memo, Suits};

#[derive(Drop)]
struct Choice {
    number: u32,
}

impl Suits<u32> for Choice {
    ghost suits = { λ limit it. it.number ≤ limit };
}

#[unconfined]
fn main() {
    let cell = Memo::new(&100u32);
    assert!(cell.get().is_none());
    let a = cell.fill(Choice { number: 23 });
    let offer = 71u32;
    let b = cell.fill(Choice { number: offer });
    println!("{} {} {} {}", offer, a.number, b.number, cell.get().unwrap().number);
}
"""


def memo_edits(src):
    yield b"71 23 23 23"
    yield b"71 23 23 23"
    # Print the rejected offer too, so a stale executable cannot pass.
    changed_offer = memo_client.replace("71u32", "99u32")
    src.write_text(changed_offer)
    yield b"99 23 23 23"
    src.write_text(changed_offer.replace("number: 23", "number: 89"))
    yield b"99 89 89 89"
    src.write_text(memo_client.replace("Choice { number: offer }", "offer"))
    yield None
    src.write_text(memo_client)
    yield b"71 23 23 23"


def run(folder, flags, name, source, changes, dependencies=()):
    src = folder / f"{name}.rt"
    exe = folder / name
    clean = folder / "clean"
    args = [compiler, "build", "--unproved", "--target", "aarch64-macos", *flags,
            "--threads", "2", "--library-crates", crates, "--crate-name", name]
    inputs = [f"{lib}={std}/{lib}.rti" for lib in crates.split(",")]
    for lib, path in dependencies:
        inputs.append(f"{lib}={path},{crates}")
    needs = ",".join([crates] + [lib for lib, _ in dependencies])
    inputs.append(f"{name}={src},{needs}")
    command = [*args, "--incremental", "--output", exe, *inputs]
    if not dependencies and flags == ["--baseline"] and "RATTLE" not in os.environ:
        command = [here / "compile.sh", "--incremental", src, exe]
    src.write_text(source)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
    ) as daemon:
        try:
            for i, first in enumerate(changes(src)):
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
                actual = subprocess.check_output([exe], input=sample, timeout=10)
                assert actual == expected, (name, flags, i, actual, expected)
            daemon.stdin.close()
            assert daemon.wait(timeout=10) == 0
            assert not list(folder.glob("*.partial"))
        except BaseException:
            daemon.kill()
            daemon.wait()
            errors.seek(0)
            print(errors.read().decode(errors="replace"))
            raise


def check_single_thread(folder):
    """A resident compiler cannot leave every link's scratch for process exit."""
    src = folder / "replay.rt"
    exe = folder / "replay"
    src.write_text(original)
    command = [compiler, "build", "--unproved", "--target", "aarch64-macos",
               "--baseline", "--incremental", "--threads", "1", "--library-crates", crates,
               "--crate-name", "replay", "--output", exe,
               *(f"{lib}={std}/{lib}.rti" for lib in crates.split(",")), f"replay={src},{crates}"]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
    ) as daemon:
        try:
            sizes = []
            for i in range(51):
                if i:
                    daemon.stdin.write(b"\n")
                    daemon.stdin.flush()
                assert select.select([daemon.stdout], [], [], 30)[0], "rebuild timed out"
                assert daemon.stdout.readline() == b"ok\n"
                if i in (10, 50):
                    # Sample the same idle process after warmup. Allow allocator
                    # slack well below the former ~80 MiB growth in 40 links.
                    sizes.append(int(subprocess.check_output(
                        ["/bin/ps", "-p", str(daemon.pid), "-o", "rss="], timeout=10)))
                    assert subprocess.check_output([exe], input=b"S1S2S3\n", timeout=10) == b"completed\n"
            daemon.stdin.close()
            assert daemon.wait(timeout=10) == 0
            assert sizes[1] - sizes[0] < 32 * 1024, f"single-thread RSS grew from {sizes[0]} to {sizes[1]} KiB"
        finally:
            if daemon.poll() is None:
                daemon.kill()
                daemon.wait()


if __name__ == "__main__":
    for flags in (["--baseline"], []):
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), flags, "replay", original, edits)
        with tempfile.TemporaryDirectory() as tmp:
            memo = here / "build/arm64/rattle/compiler/base/memo/src/lib.rt"
            run(Path(tmp), flags, "choices", memo_client, memo_edits, [("memo", memo)])
        print(f"{flags or 'default'} incremental replay, module and memo edits passed")
    with tempfile.TemporaryDirectory() as tmp:
        check_single_thread(Path(tmp))
    print("single-thread incremental residency passed")
