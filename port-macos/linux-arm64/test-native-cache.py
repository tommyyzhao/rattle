#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Test equivalent cached and uncached release links on a Linux ARM64 kit."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def test(kit, work):
    cache = work / "cache"
    program = work / "output"
    source = work / "app.rt"
    module = work / "number.rt"
    source.write_text('mod number;\n#[unconfined]\nfn main() { println!("{}", number::get()); }\n')
    module.write_text("pub fn get() -> u64 { 123 }\n")

    def build(expect, cached=True):
        start = time.monotonic()
        result = subprocess.run([kit / "compile-native.sh", "--release", source, program],
                                env=dict(os.environ, RATTLE_OBJECT_CACHE=str(cache) if cached else ""),
                                timeout=900, capture_output=True)
        elapsed = time.monotonic() - start
        if result.returncode or subprocess.check_output([program], timeout=10) != expect:
            raise ValueError(result.stderr[-1000:])
        return (program.read_bytes(), result.stderr), elapsed

    plain, cold = build(b"123\n", False)
    first, miss = build(b"123\n")
    entry, = cache.glob("*.native")
    before = entry.stat()
    second, hit = build(b"123\n")
    if first != plain or second != plain or not os.path.samestat(before, entry.stat()):
        raise ValueError("unstable executable, notes or cache hit")
    print(f"uncached {cold:.3f}s, miss {miss:.3f}s, hit {hit:.3f}s", flush=True)
    entry.write_bytes(entry.read_bytes()[:-1])
    if build(b"123\n")[0] != plain:
        raise ValueError("truncated cache was not rebuilt correctly")
    stamp = module.stat()
    module.write_text("pub fn get() -> u64 { 987 }\n")
    os.utime(module, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    changed = build(b"987\n")[0]
    # Same interface, body length and timestamp. Compare the complete
    # binary and diagnostics against a fresh build after invalidation.
    if changed != build(b"987\n", False)[0]:
        raise ValueError("cached module edit differs from a clean build")
    if changed[0] == plain[0]:
        raise ValueError("module edit did not change the executable")
    module.write_text("pub fn get() -> u64 { false }\n")
    result = subprocess.run([kit / "compile-native.sh", "--release", source, program],
                            env=dict(os.environ, RATTLE_OBJECT_CACHE=str(cache)),
                            timeout=60, capture_output=True)
    if result.returncode != 1 or b"expected" not in result.stderr or program.read_bytes() != changed[0]:
        raise ValueError("invalid input was accepted or damaged the last good output")
    print("cache corruption, same-size module edit and invalid source checks passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        test(Path(sys.argv[1]).resolve(), Path(tmp).resolve())
