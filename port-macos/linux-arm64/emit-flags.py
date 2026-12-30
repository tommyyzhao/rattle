#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the staged ARM64 encoder's flag method and export its actual instructions."""
from pathlib import Path
import argparse
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
DRIVER = """
#[unconfined]
fn emit(source: u32, bit: u32, flag: u32) {
    let mut w = Words::new();
    w.linux_flag(source, bit, flag);
    assert!(!w.is_bad);
    assert!(w.len == 3 || w.len == 4);
    println!("{} {} {} {} {} {} {}", source, bit, flag, w.words[0], w.words[1], w.words[2], w.words[3]);
}

#[unconfined]
fn main() {
    for bit in 0..64u32 {
        emit(19, bit, 1);
    }
    emit(22, 0, 1);
    emit(21, 31, 0);
    emit(21, 63, 0);
}
"""


def probe(kit, staged):
    # Keep the encoder's representation, constants, put, field and linux_flag.
    # The other methods depend on the compiler's machine description.
    text = (staged / "rattle/compiler/backend/x86/encode/src/words.rt").read_text()
    start = text.index("pub const ADDRESS:")
    cut = text.index("    pub fn g(")
    field = text.index("    pub fn field(")
    end = text.index("\n    }", field) + len("\n    }")
    extra = text.index("// SPDX-License-Identifier", end)
    encoder = text[start:cut] + text[field:end] + "\n}\n" + text[extra:]
    with tempfile.TemporaryDirectory() as name:
        source = Path(name) / "flags.rt"
        source.write_text("#[derive(Clone, Copy)]\npub enum Size { S32, S64 }\n" + encoder + DRIVER)
        exe = source.with_suffix("")
        subprocess.run([kit / "compile-native.sh", source, exe], check=True, timeout=180)
        subprocess.run([exe], check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("staged", type=Path)
    args = parser.parse_args()
    probe(args.kit.resolve(), args.staged.resolve())
