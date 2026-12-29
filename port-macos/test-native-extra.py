#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check application semantics in both a native.py extra crate and its dependency."""
from pathlib import Path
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
"""
demo = """use core::hint::black_box;

fn main() {
    let x = black_box(0x81234567u32);
    println!("{}", x as i16 as u64);
    println!("{}", helper::narrow(x));
    println!("{}", helper::narrow(black_box(0x81238123u32)));
    println!("{}", helper::increment(black_box(255u8)));
}
"""


def check(root, flags):
    out = root / "out"
    subprocess.run([sys.executable, driver, out, "demo", *flags,
                    "--extra", f"helper={root}/helper/lib.rt,core,std",
                    "--extra", f"demo={root}/demo/main.rt,core,std,helper"],
                   check=True, timeout=120)
    result = subprocess.run([out / "demo"], capture_output=True, timeout=20)
    stdout, panic = outcome(result, "rattle", "demo")
    # The low half of 0x81238123 is negative as i16 and must sign-extend.
    expected = f"17767\n17767\n{(1 << 64) - 0x7EDD}\n".encode()
    if stdout != expected or not panic or panic[:2] != (b"lib.rt", b"8") or b"overflow" not in panic[3]:
        raise ValueError(f"{flags}: expected narrowing and checked addition, got {stdout!r}, {panic!r}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-extra-") as temp:
        root = Path(temp)
        for path, source in [("helper/lib.rt", helper), ("demo/main.rt", demo)]:
            (root / path).parent.mkdir()
            (root / path).write_text(source)
        for flags in ([], ["-O3"]):
            check(root, flags)
            print(f"{flags or ['--baseline']}: extra crate casts and checked overflow passed")
