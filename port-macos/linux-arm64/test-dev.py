#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check warm, edited, malformed and multi-file native developer invocations."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def test(kit, root, direct=False):
    cache = root / "private"
    cache.mkdir(mode=0o700)
    record = cache / "check"
    source = root / "main.rt"

    def invoke(mode="check", ok=True):
        driver = "dev-check" if direct and mode == "check" else "dev.sh"
        p = subprocess.run([kit / driver, mode, "main.rt"], cwd=root,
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
    if (kit / "dev-check").exists():
        for name in ("core.rtc", "std.rtc"):
            layout = kit / name
            before = record.stat()
            shutil.copyfile(layout, replacement)
            replacement.replace(layout)
            invoke()
            if os.path.samestat(before, record.stat()):
                raise ValueError(f"{name} replacement reused a prior check")
            valid = layout.read_bytes()
            layout.write_bytes(b"broken")
            failed = subprocess.run([kit / ("dev-check" if direct else "dev.sh"), "check", "main.rt"],
                                    cwd=root, env=dict(os.environ, RATTLE_DEV_CACHE=str(cache)),
                                    capture_output=True, timeout=60)
            if failed.returncode != 1 or name.encode() not in failed.stderr:
                raise ValueError((name, failed.returncode, failed.stderr[-500:]))
            layout.write_bytes(valid)
            invoke()
        print("layout replacement, corruption and recovery passed")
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
    # An invalid save must not evict the last usable result. Restore the
    # exact bytes by rename, then require reuse even with a different inode.
    replacement.write_bytes(helper.read_bytes())
    helper.write_text("pub fn value() -> u64 { false }\n")
    invoke(ok=False)
    invoke("run", ok=False)
    replacement.replace(helper)
    invoke()
    if invoke("run") != b"12345\n" or not os.path.samestat(old_app, app.stat()):
        raise ValueError("identical repair rebuilt the application")
    if (kit / "dev-check").is_file() and not os.path.samestat(old_check, record.stat()):
        raise ValueError("identical repair repeated the native check")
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
    if direct:
        # The direct scan and the script's explicit list must serialize
        # identical keys, even when the final sibling changes.
        for value in (3, 4):
            other.write_text(f"pub fn value() -> u64 {{ {value} }}\n")
            invoke()
            prior = record.stat()
            subprocess.run([kit / "dev.sh", "check", "main.rt"], cwd=root,
                           env=dict(os.environ, RATTLE_DEV_CACHE=str(cache)), check=True, timeout=60)
            if not os.path.samestat(prior, record.stat()):
                raise ValueError("script and direct check disagree on the same inputs")
        # Hold every stat field constant. Alter just the cached bytes
        # for each input, including the last sibling, one at a time.
        baseline = record.read_bytes()
        for path in (source, helper, other):
            raw = path.read_bytes()
            if baseline.count(raw) != 1:
                raise ValueError(f"missing or duplicate cache input {path}")
            record.write_bytes(baseline.replace(raw, raw[:-1] + b" "))
            invoke()
            if record.read_bytes() != baseline:
                raise ValueError(f"ignored changed cache bytes for {path}")
        print("direct and script keys matched, three byte-only changes invalidated")
        # Replace only this test kit's symlink with a delegation marker.
        driver = kit / "dev.sh"
        driver.unlink()
        driver.write_text("#!/bin/sh\nexit 47\n")
        driver.chmod(0o755)

        def check_route(expected, file="main.rt"):
            result = subprocess.run([kit / "dev-check", "check", file], cwd=root,
                                    env=dict(os.environ, RATTLE_DEV_CACHE=str(cache)),
                                    capture_output=True, timeout=60)
            if result.returncode != expected:
                raise ValueError((file, result.returncode, expected, result.stderr[-500:]))

        source.write_text(text)
        check_route(0)
        check_route(47, "other.rt")
        for suspect in ("include", "env!", "macro", "path", "mod", "\x00"):
            source.write_text(text + "// " + suspect)
            check_route(47)
        source.write_text(text + "// " + "x" * (1024 * 1024))
        check_route(47)
        source.write_text("mod helper;\n" + text)
        helper.write_text("pub fn value() -> u64 { 1 }\n")
        (root / "helper").mkdir()
        check_route(47)
        (root / "helper").rmdir()
        helper.unlink()
        helper.symlink_to(other)
        check_route(47)
        print("direct check and conservative delegation controls passed")
    print("second sibling edit and conservative bypass passed")
    print("executable reuse, damage, compiler image and library replacement, warm check, restored timestamp, invalid run, corrupt record, repair and module edit passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(sys.argv[1]).resolve(), Path(tmp), "--direct" in sys.argv[2:])
