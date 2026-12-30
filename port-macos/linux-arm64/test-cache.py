#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise native target selection and cache invalidation with real compiler output."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def snapshot(kit, work):
    # Simulate a dependency changing after key calculation and reverting
    # before the final check. A backend reading the original would cache B
    # under the key for A. Keep the real opt/llc identities on PATH.
    fake = work / "fixture"
    fake.mkdir()
    (fake / "rattle-arm64").symlink_to(kit / "rattle-arm64")
    dep = fake / "dep.rtb"
    dep.write_bytes(b"A")
    (fake / "backend.sh").write_text('''set -eu
printf B > "$1/dep.rtb"
cat "$5" > "$2/app.o"
printf A > "$1/dep.rtb"
''')
    for i in range(2):
        tmp = fake / str(i)
        tmp.mkdir()
        subprocess.run([sys.executable, "-I", "-S", kit / "object-cache.py",
                        fake / "cache", fake, tmp, "fixture", "quick", dep], check=True, timeout=20)
        if (tmp / "app.o").read_bytes() != b"A":
            raise ValueError("backend read a different input than the cache hashed")


def check(kit, work):
    snapshot(kit, work)
    # A recognized source target must never select the x86 linker.
    link = subprocess.run([kit / "frontend", "link", "--crate-name", "app",
                           "--output", work / "unsupported", "--unproved", "--target",
                           "aarch64-linux", "a.object"], capture_output=True, timeout=20)
    if link.returncode != 1 or b"aarch64-linux supports only" not in link.stderr:
        raise ValueError(f"unexpected link result: {link!r}")

    cache = work / "objects"
    source = work / "probe.rt"
    dep = work / "number.rs"
    source.write_text('''#![targets("aarch64-linux")]
mod number;
#[unconfined]
fn main() { println!("{}", number::get()); }
''')
    dep.write_text('''#[cfg(all(unix, target_arch = "aarch64", target_os = "linux"))]
pub fn get() -> u32 { 421 }
#[cfg(any(target_arch = "x86_64", target_os = "macos", windows))]
pub fn get() -> u32 { 999 }
''')

    def build(dest, release=False, cached=True, expected=b"421\n"):
        flags = ["--release"] if release else []
        env = dict(os.environ, RATTLE_OBJECT_CACHE=str(cache) if cached else "")
        start = time.monotonic()
        result = subprocess.run([kit / "compile.sh", *flags, source, dest],
                                env=env, timeout=120, capture_output=True)
        seconds = time.monotonic() - start
        if result.returncode or subprocess.check_output([dest], timeout=10) != expected:
            raise ValueError(f"unexpected build or output: {result.stderr!r}")
        return dest.read_bytes(), seconds

    app = work / "program"
    baseline, cold = build(app, cached=False)
    first, miss = build(app)
    entry, = cache.glob("*.rco")
    stamp = entry.stat().st_mtime_ns
    times = []
    for _ in range(5):
        binary, seconds = build(app)
        if binary != baseline or first != baseline or entry.stat().st_mtime_ns != stamp:
            raise ValueError("expected a hit and byte-identical output")
        times.append(seconds)
    print(f"quick uncached {cold:.3f}s, miss {miss:.3f}s, median hit {statistics.median(times):.3f}s",
          flush=True)
    data = entry.read_bytes()
    for broken in (data[:48], data[:-1] + bytes([data[-1] ^ 1])):
        entry.write_bytes(broken)
        if build(app)[0] != baseline or entry.read_bytes() != data:
            raise ValueError("damaged entry was not repaired")

    entry.unlink()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(build, [work / "a", work / "b"]))
    if any(out != baseline for out, _ in results) or entry.read_bytes() != data:
        raise ValueError("concurrent cache publication differed")
    fast = build(app, release=True)[0]
    if len(list(cache.glob("*.rco"))) != 2 or fast != build(app, release=True, cached=False)[0]:
        raise ValueError("quick and release pipelines were not isolated")

    old = dep.stat()
    dep.write_text(dep.read_text().replace("421", "422"))
    os.utime(dep, ns=(old.st_atime_ns, old.st_mtime_ns))
    changed = build(app, expected=b"422\n")[0]
    if changed == baseline or entry.read_bytes() == data:
        raise ValueError("same-size dependency edit did not invalidate the object")
    for bad in ('fn main() { let x: u8 = "wrong"; }',
                '#![targets("x86_64-linux")]\nfn main() {}'):
        source.write_text(bad)
        result = subprocess.run([kit / "compile.sh", source, app], timeout=30, capture_output=True,
                                env=dict(os.environ, RATTLE_OBJECT_CACHE=str(cache)))
        if result.returncode != 1 or app.read_bytes() != changed:
            raise ValueError(f"failed to reject source safely: {result!r}")
    print("ARM64 cfg, corruption, concurrent writers, modes, dependency edits and rejection passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp).resolve())
