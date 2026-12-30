#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile a real stack overflow and check the Linux ARM64 failure path."""
import argparse
from pathlib import Path
import resource
import signal
import subprocess
import tempfile

from native_elf import overflow_address

SOURCE = """#[inline(never)]
#[unconfined]
fn descend(n: u64) -> u64 {
    if n == 0 {
        return 7;
    }
    let v = descend(n.wrapping_sub(1));
    v.wrapping_mul(n).wrapping_add(1)
}

#[unconfined]
fn main() {
    let mut args = std::env::try_args().unwrap();
    args.next();
    let n: u64 = args.next().unwrap().parse().unwrap();
    println!("{}", descend(n));
}
"""
MESSAGE = b"thread 'main' has overflowed its stack\nfatal runtime error: stack overflow\n"


def limit():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_STACK, (1 << 20, 1 << 20))


def test(kit, work):
    overflow_address((kit / "rattle-compiler.elf").read_bytes())
    src = work / "stack.rt"
    src.write_text(SOURCE)
    program = work / "program"
    for mode in ("--mixed", "--strict"):
        subprocess.run([kit / "compile-native.sh", mode, src, program], check=True, timeout=180)
        raw = program.read_bytes()
        pc = overflow_address(raw)
        changed = bytearray(raw)
        changed[pc] ^= 1
        try:
            overflow_address(bytes(changed))
        except ValueError as error:
            if "unexpected ARM64 overflow handler" not in str(error):
                raise
        else:
            raise AssertionError("accepted a changed handler")
        for n, status, output, message in ((2, 0, b"17\n", b""),
                                            (10000000, -signal.SIGTRAP, b"", MESSAGE)):
            result = subprocess.run([program, str(n)], capture_output=True, preexec_fn=limit, timeout=15)
            if (result.returncode, result.stdout, result.stderr) != (status, output, message):
                raise ValueError((mode, n, result.returncode, result.stdout[:100], result.stderr[:200]))
        with open("/dev/full", "wb") as full:
            failed = subprocess.run([program, "10000000"], stdout=subprocess.PIPE, stderr=full,
                                    preexec_fn=limit, timeout=15)
        if failed.returncode != -signal.SIGTRAP or failed.stdout:
            raise ValueError("failed diagnostic write changed overflow behavior")
        print(mode, "normal return, stack diagnostic, SIGTRAP and failed write passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.kit.resolve(), Path(tmp))
