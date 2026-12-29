#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Call one C library from rustc and both native Rattle generators on Apple Silicon."""
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
source = here / "ffi/arguments.rs"
values = here.parent / "rattle/tests/ffi/values/values.c"
cases = "odd wrapped last_pair whole_word spill packed bytes17 mixed pair ninth stack128 words7 words8".split()
expected = "".join(f"{name} true\n" for name in cases).encode()


def build(*args):
    result = subprocess.run(args, capture_output=True, timeout=150)
    if result.returncode:
        sys.exit(f"{args[0]} failed ({result.returncode}): {result.stdout[-1500:]!r} {result.stderr[-1500:]!r}")


def check(binary, label):
    result = subprocess.run([binary], capture_output=True, timeout=10)
    if result.returncode or result.stderr or result.stdout != expected:
        print(f"{label}: exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr[:400]!r}")
        return False
    print(f"{label}: {len(cases)} C ABI checks passed")
    return True


with tempfile.TemporaryDirectory() as work:
    passed = True
    for opt, flags in [("-O2", []), ("-O0", ["-O3"])]:
        out = Path(work) / opt
        out.mkdir()
        image = out / "libargs.dylib"
        build("clang", "-dynamiclib", "-fno-lto", opt, here / "ffi/arguments.c", values,
              "-install_name", "@executable_path/libargs.dylib", "-o", image)
        build("rustc", "--edition=2024", source, "-L", out, "-l", "dylib=args",
              "-C", "opt-level=" + ("3" if flags else "0"), "-o", out / "reference")
        build(sys.executable, here / "native.py", out, "arguments", *flags,
              "--image", image, "--extra", f"arguments={source},core,std")
        passed &= check(out / "reference", f"Clang {opt}, rustc {'-O3' if flags else '-O0'}")
        passed &= check(out / "arguments", f"Clang {opt}, Rattle {flags[0] if flags else '--baseline'}")
    sys.exit(int(not passed))
