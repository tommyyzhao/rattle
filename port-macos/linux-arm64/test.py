#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the Linux bootstrap frontend, backend and independent replay oracles."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))


def elf(path):
    header = subprocess.check_output(["readelf", "-hW", path], text=True)
    segments = subprocess.check_output(["readelf", "-lW", path], text=True)
    if "AArch64" not in header or "ELF64" not in header or "DYN" not in header:
        raise ValueError(f"{path}: expected AArch64 PIE")
    for line in segments.splitlines():
        if line.strip().startswith(("LOAD ", "GNU_STACK ")):
            flags = "".join(line.split()[6:-1])
            if "W" in flags and "E" in flags:
                raise ValueError(f"{path}: writable executable segment")


def check(kit, refs, work, options):
    optimized = options in (["--native", "--release"], ["--native", "--separate"])
    timeout = 900 if optimized else 120
    print("page size", os.sysconf("SC_PAGE_SIZE"), flush=True)
    if options in (["--native"], ["--native", "--mixed"]) or optimized:
        from native_elf import verify
        verify(kit / "front")
        compiler = [kit / "compile-native.sh", *options[1:]]
    else:
        elf(kit / "frontend")
        compiler = [kit / "compile.sh", *options]
    for name in ("rate", "term", "budget", "handles"):
        root = PORT / "examples" / name
        source = root / ("guard.rt" if name == "rate" else "main.rt")
        app = work / name
        start = time.monotonic()
        subprocess.run([*compiler, source, app], check=True, timeout=timeout)
        print(f"{name} built in {time.monotonic()-start:.3f}s, {app.stat().st_size} bytes", flush=True)
        elf(app)
        if name == "handles":
            if subprocess.check_output([app], timeout=10) != b"255 generations, 0 live handles\n":
                raise ValueError("handle lifetime mismatch")
            continue
        suite = runpy.run_path(str(PORT / f"test-{name}.py"))
        binaries = [refs / f"{name}-rust", app]
        if name == "rate":
            suite["check"](work, binaries=binaries)
        elif name == "term":
            lines, answers, _ = suite["corpus"]()
            more, expected = zip(*suite["index_cases"]())
            suite["check"](work, lines + more, answers + expected, binaries=binaries)
        else:
            data, answers = suite["corpus"]()
            more, expected = suite["corpus"](suite["width_histories"])
            print(len((answers + expected).splitlines()), "budget transitions")
            suite["check"](work, data + more, answers + expected, binaries=binaries)

    system = work / "system"
    subprocess.run([*compiler, PORT / "linux-arm64/system.rt", system], check=True, timeout=timeout)
    elf(system)
    source = work / "data file"
    source.write_bytes(b"payload")
    for seed in (0, 13, 65535):
        output = subprocess.check_output([system, source, str(seed)], timeout=10)
        if output != f"payload 7 {(69999 ^ seed) + seed}\n".encode():
            raise ValueError(f"argv/file/thread mismatch: {output!r}")
    print("argv, file metadata, heap growth and thread joins matched")

    # A rejected source must not replace a previously runnable program.
    bad = work / "bad.rt"
    bad.write_text('fn main() { let a: u8 = "wrong"; }\n')
    old = app.read_bytes()
    result = subprocess.run([*compiler, bad, app], capture_output=True, timeout=20)
    if result.returncode != 1 or b"expected" not in result.stderr or app.read_bytes() != old:
        raise ValueError(f"failed to reject invalid input safely: {result!r}")
    print("invalid input rejected, previous executable preserved")

    # Refuse an unsupported host call before publishing a binary.
    bad.write_text('#![dialect(Rust)]\nfn main() { std::fs::create_dir("sample").unwrap(); }\n')
    result = subprocess.run([*compiler, bad, app], capture_output=True, timeout=timeout)
    if result.returncode != 1 or b"no system call mkdir" not in result.stderr or app.read_bytes() != old:
        raise ValueError(f"unexpected unsupported-call result: {result!r}")
    print("unsupported host call rejected before linking")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=".") as folder:
        check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(folder).resolve(), sys.argv[3:])
