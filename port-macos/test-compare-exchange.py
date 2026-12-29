#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check strong compare_exchange values and literal orderings on Apple Silicon."""
import argparse
from itertools import product
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
WIDTHS = (8, 16, 32, 64)
SUCCESS = ("Relaxed", "Release", "Acquire", "AcqRel", "SeqCst")
FAILURE = ("Relaxed", "Acquire", "SeqCst")


def program():
    # Literal arguments exercise the front end's ordering checks. The first
    # comparison differs only in the top bit, even on the wider types.
    lines = ["use std::sync::atomic::{AtomicU8, AtomicU16, AtomicU32, AtomicU64, Ordering};"]
    calls, expected = [], []
    for width, success, failure in product(WIDTHS, SUCCESS, FAILURE):
        label = f"u{width}_{success}_{failure}".lower()
        high, maximum = (1 << (width - 1)) + 1, (1 << width) - 1
        calls.append(f"    {label}();")
        lines.extend([f"fn {label}() {{",
                      f"    let slots = [AtomicU{width}::new(90), AtomicU{width}::new({high}), AtomicU{width}::new(165)];"])
        value = high
        # Each tuple gives the source expression, its independently expected
        # value and the replacement. After reset, the cell is zero but the
        # returned value is still MAX. Use it to start two failed attempts.
        attempts = [
            ("1", 1, 0), (str(high), high, maximum),
            (str(maximum), maximum, maximum), (str(maximum), maximum, 0),
            ("old", maximum, high), (f"old ^ {high}", high, maximum),
            ("old", 0, high), ("old", 0, maximum), ("old", high, 0),
        ]
        for expression, current, new in attempts:
            lines.extend([
                f"    let result = slots[1].compare_exchange({expression}, {new}, Ordering::{success}, Ordering::{failure});",
                "    let (ok, old) = match result { Ok(x) => (true, x), Err(x) => (false, x) };",
                f'    println!("{label} {{}} {{}} {{}} {{}} {{}}", ok, old as u64, slots[0].load(Ordering::Acquire) as u64,',
                "        slots[1].load(Ordering::Acquire) as u64, slots[2].load(Ordering::Acquire) as u64);",
            ])
            old = value
            if current == old:
                value = new
            expected.append(f"{label} {str(current == old).lower()} {old} 90 {value} 165\n".encode())
        lines.append("}")
    return "\n".join([*lines, "fn main() {", *calls, "}", ""]), expected


def check_orders(root, built):
    # Compile each invalid call separately so one refusal cannot mask another.
    compiler = Path(os.environ.get("RATTLE", HERE / "build/rattle-a64")).resolve()
    source = root / "order.rt"
    args = [compiler, "bodies", "--target", "aarch64-macos", "--crate-name", "order",
            "--library-crates", "core,os,access,heap,global,alloc,std", "--checks", "order",
            "--lossy-casts", "order", "--output", root / "order.bodies"]
    for dep in ("core", "std"):
        args.extend(["--interface", built / f"{dep}.interface",
                     "--codegen-interface", built / f"{dep}.codegen-interface"])
    refused = 0
    for width, success, failure in product(WIDTHS, SUCCESS, ("Release", "AcqRel")):
        source.write_text(f"""use std::sync::atomic::{{AtomicU{width}, Ordering}};
fn main() {{
    let a = AtomicU{width}::new(0);
    let _result = a.compare_exchange(0, 1, Ordering::{success}, Ordering::{failure});
}}
""")
        result = subprocess.run([*args, source], capture_output=True, timeout=30)
        if result.returncode <= 0 or b"this orders a load, which can't release" not in result.stderr:
            raise ValueError(f"u{width} {success}/{failure}: expected a load diagnostic, got {result.stderr[:500]!r}")
        refused += 1
    print(f"{refused} invalid failure orderings refused")


def check_output(binary, mode, expected):
    run = subprocess.run([binary], capture_output=True, check=True, timeout=20)
    rows = run.stdout.splitlines(keepends=True)
    if len(rows) != len(expected) or run.stderr:
        raise ValueError(f"{mode}: got {len(rows)} rows and stderr {run.stderr[:200]!r}")
    for wanted, actual in zip(expected, rows):
        if actual != wanted:
            raise ValueError(f"{mode}: expected {wanted!r}, got {actual!r}")
    print(f"{mode}: {len(rows)} exchanges matched")


def main(root, rustc):
    source = root / "src/main.rt"
    source.parent.mkdir()
    text, expected = program()
    source.write_text(text)
    if rustc:
        subprocess.run([rustc, "--edition=2021", "-O", source, "-o", root / "rust"], check=True, timeout=120)
        check_output(root / "rust", "Rust", expected)
    for mode, flags in (("baseline", []), ("optimized", ["-O3"]), ("specialized", ["-O3", "--proved"])):
        built = root / mode
        subprocess.run([sys.executable, HERE / "native.py", built, "cas",
                        "--extra", f"cas={source},core,std", *flags], check=True, timeout=240)
        check_output(built / "cas", mode, expected)
    check_orders(root, root / "optimized")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rustc", help="also run the same positive cases with this Rust compiler")
    args = parser.parse_args()
    os.environ.setdefault("RATTLE_JOBS", "2")
    with tempfile.TemporaryDirectory(prefix="rattle-cas-") as folder:
        main(Path(folder), args.rustc)
