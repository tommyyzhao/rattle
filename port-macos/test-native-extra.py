#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check application semantics in both a native.py extra crate and its dependency."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from edge_outcome import outcome


driver = Path(__file__).resolve().with_name("native.py")
helper = """#[inline(never)]
pub fn narrow(x: u32) -> u64 {
    x as i16 as u64
}

#[inline(never)]
pub fn increment(x: u8) -> u8 {
    x + 1
}

#[inline(never)]
pub fn narrow32(x: u64) -> u64 {
    x as i32 as u64
}
"""
demo = """use core::hint::black_box;
use std::io::{self, BufWriter, Write};

fn main() {
    let mut out = BufWriter::new(io::stdout());
    for upper in [0u32, 1, 0x8123, 0xffff] {
        for low in 0u32..65536 {
            let x = black_box((upper << 16) | low);
            out.write_all(&helper::narrow(x).to_le_bytes()).unwrap();
        }
    }
    for upper in [0u64, 1, 0x81234567, 0xffffffff] {
        for middle in [0u64, 0x7fff, 0x8000, 0x8123, 0xffff] {
            for low in 0u64..65536 {
                let x = black_box((upper << 32) | (middle << 16) | low);
                out.write_all(&helper::narrow32(x).to_le_bytes()).unwrap();
            }
        }
    }
    out.flush().unwrap();
    let x = black_box(0x81234567u32);
    println!("{}", x as i16 as u64);
    println!("{}", helper::narrow(x));
    println!("{}", helper::narrow(black_box(0x81238123u32)));
    println!("{}", helper::increment(black_box(255u8)));
}
"""


def check_casts(stdout):
    # All four discarded prefixes must produce the same signed sequence.
    # Compare every word, independently of the compiler's own comparisons.
    offset = 0
    for bits, starts in [(16, [0]), (32, [0, 0x7fff0000, 0x80000000, 0x81230000, 0xffff0000])]:
        for prefix in range(4):
            for start in starts:
                if len(stdout) - offset < 65536 * 8:
                    raise ValueError(f"truncated i{bits} sweep at prefix #{prefix}, start {start:#x}")
                for x in range(start, start + 65536):
                    expected = x if x < (1 << (bits - 1)) else x - (1 << bits)
                    actual, = struct.unpack_from("<q", stdout, offset)
                    if actual != expected:
                        raise ValueError(f"i{bits} prefix #{prefix}, low {x:#x}: expected {expected}, got {actual}")
                    offset += 8
    return stdout[offset:]


def check(root, flags):
    out = root / "out"
    subprocess.run([sys.executable, driver, out, "demo", *flags,
                    "--extra", f"helper={root}/helper/lib.rt,core,std",
                    "--extra", f"demo={root}/demo/main.rt,core,std,helper"],
                   check=True, timeout=120)
    result = subprocess.run([out / "demo"], capture_output=True, timeout=20)
    stdout, panic = outcome(result, "rattle", "demo")
    stdout = check_casts(stdout)
    # The low half of 0x81238123 is negative as i16 and must sign-extend.
    expected = f"17767\n17767\n{(1 << 64) - 0x7EDD}\n".encode()
    if stdout != expected or not panic or panic[:2] != (b"lib.rt", b"8") or b"overflow" not in panic[3]:
        raise ValueError(f"{flags}: expected narrowing and checked addition, got {stdout[:128]!r}, {panic!r}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-extra-") as temp:
        root = Path(temp)
        for path, source in [("helper/lib.rt", helper), ("demo/main.rt", demo)]:
            (root / path).parent.mkdir()
            (root / path).write_text(source)
        for flags in ([], ["-O3"]):
            check(root, flags)
            print(f"{flags or ['--baseline']}: extra crate casts and checked overflow passed")
