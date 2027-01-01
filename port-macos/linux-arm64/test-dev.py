#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check warm, edited, malformed and multi-file native developer invocations."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def test(kit, root):
    cache = root / "private"
    cache.mkdir(mode=0o700)
    record = cache / "check"
    source = root / "main.rt"

    def invoke(mode="check", ok=True):
        p = subprocess.run([kit / "dev.sh", mode, "main.rt"], cwd=root,
                           env=dict(os.environ, RATTLE_DEV_CACHE=str(cache)),
                           capture_output=True, timeout=60)
        if (p.returncode == 0) != ok or (not ok and b"u64" not in p.stderr):
            raise ValueError((mode, p.returncode, p.stdout, p.stderr))
        return p.stdout

    text = '#[unconfined]\nfn main() { let x: u64 = 12345; println!("{}", x); }\n'
    source.write_text(text)
    invoke()
    first = record.stat()
    invoke()
    if not os.path.samestat(first, record.stat()):
        raise ValueError("expected a cache hit")
    source.write_text(text + "// café\n")
    invoke()
    prior = record.stat()
    stamp = source.stat()
    source.write_text(text + "// café\n\n")
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    invoke()
    if os.path.samestat(prior, record.stat()):
        raise ValueError("trailing newline edit was ignored")
    source.write_text(text)
    invoke()
    stamp = source.stat()
    source.write_text(text.replace("12345", "false"))
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    invoke(ok=False)
    invoke("run", ok=False)
    source.write_text(text.replace("12345", "54321"))
    record.write_bytes(b"truncated")
    invoke()
    if invoke("run") != b"54321\n":
        raise ValueError("stale result after repair")
    app = cache / "app"
    initial = app.stat()
    if invoke("run") != b"54321\n" or not os.path.samestat(initial, app.stat()):
        raise ValueError("unchanged program was not reused")
    app.write_bytes(b"truncated")
    if invoke("run") != b"54321\n":
        raise ValueError("did not recover from a damaged executable")
    # Use an alternate private kit to exercise library invalidation
    # without touching the caller's installation.
    original = kit
    kit = root / "kit"
    kit.mkdir()
    for path in original.iterdir():
        (kit / path.name).symlink_to(path)
    # A hosted kit can change its compiler without replacing front.
    # Keep the launcher stable even on standalone and LLVM test kits.
    image = kit / "rattle-compiler.elf"
    if not image.exists():
        image.write_bytes(b"initial")
    invoke()
    invoke("run")
    old_check, old_app = record.stat(), app.stat()
    replacement = kit / "replacement"
    shutil.copy(image, replacement)
    replacement.replace(image)
    invoke()
    if os.path.samestat(old_check, record.stat()):
        raise ValueError("compiler image replacement reused a successful check")
    if invoke("run") != b"54321\n" or os.path.samestat(old_app, app.stat()):
        raise ValueError("compiler image replacement reused a stale executable")
    library = kit / "core.rti"
    previous = app.stat()
    library.unlink()
    shutil.copyfile(original / library.name, library)
    if invoke("run") != b"54321\n" or os.path.samestat(previous, app.stat()):
        raise ValueError("library replacement did not invalidate the executable")
    source.write_text("mod helper;\n" + text.replace("12345", "helper::value()"))
    helper = root / "helper.rt"
    helper.write_text("pub fn value() -> u64 { 12345 }\n")
    invoke()
    if invoke("run") != b"12345\n":
        raise ValueError("wrong module result")
    old_check, old_app = record.stat(), app.stat()
    invoke()
    if invoke("run") != b"12345\n" or not os.path.samestat(old_app, app.stat()) or not os.path.samestat(old_check, record.stat()):
        raise ValueError("unchanged flat module was not reused")
    stamp = helper.stat()
    helper.write_text("pub fn value() -> u64 { 67890 }\n")
    os.utime(helper, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    invoke()
    if invoke("run") != b"67890\n" or os.path.samestat(old_check, record.stat()):
        raise ValueError("stale module after restoring timestamp")
    helper.write_text("pub fn value() -> u64 { false }\n")
    invoke(ok=False)
    invoke("run", ok=False)
    # Every sibling participates in the key. Nested declarations bypass
    # the cache, even when their contents have not changed.
    source.write_text("mod helper;\nmod other;\n" + text.replace("12345", "helper::value() + other::value()"))
    helper.write_text("pub fn value() -> u64 { 5 }\n")
    other = root / "other.rt"
    other.write_text("pub fn value() -> u64 { 9 }\n")
    invoke()
    if invoke("run") != b"14\n":
        raise ValueError("incorrect multi-module result")
    other.write_text("pub fn value() -> u64 { 8 }\n")
    if invoke("run") != b"13\n":
        raise ValueError("missed edit in second sibling")
    previous = record.stat(), app.stat()
    other.write_text("// mod nested;\npub fn value() -> u64 { 2 }\n")
    invoke()
    if invoke("run") != b"7\n" or not all(os.path.samestat(a, b) for a, b in
                                            zip(previous, (record.stat(), app.stat()))):
        raise ValueError("ambiguous dependency was cached")
    print("second sibling edit and conservative bypass passed")
    print("executable reuse, damage, compiler image and library replacement, warm check, restored timestamp, invalid run, corrupt record, repair and module edit passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(sys.argv[1]).resolve(), Path(tmp))
