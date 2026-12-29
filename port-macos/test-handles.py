#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the ledger and check that its public API requires each handle exactly once."""
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "examples/handles"
BAD = {
    "lost": ("error[lost-value]", "let _handle = book.open(1).unwrap();"),
    "receipt": ("error: expected `Handle`, found `Receipt`", """
        let handle = book.open(1).unwrap();
        let receipt = handle.receipt();
        release(&mut book, handle);
        release(&mut book, receipt);
    """),
    "double_release": ("error[moved-value]", """
        let handle = book.open(1).unwrap();
        release(&mut book, handle);
        release(&mut book, handle);
    """),
    "double_transfer": ("error[moved-value]", """
        let handle = book.open(1).unwrap();
        let next = match book.transfer(handle, 2) {
            Ok(next) => next,
            Err(original) => original,
        };
        release(&mut book, next);
        match book.transfer(handle, 3) {
            Ok(next) => release(&mut book, next),
            Err(original) => release(&mut book, original),
        }
    """),
}


def check(folder):
    binary = folder / "handles"
    main = EXAMPLE / "main.rt"
    for flags in (["--proved"], []):
        subprocess.run([HERE / "compile.sh", *flags, main, binary], check=True, timeout=180)
        run = subprocess.run([binary], capture_output=True, check=True, timeout=15)
        if run.stdout != b"255 generations, 0 live handles\n" or run.stderr:
            raise ValueError(f"{flags}: unexpected output {run.stdout!r} {run.stderr!r}")

    # All negative cases use the example's public API and release helper.
    prefix, marker, _ = main.read_text().partition("fn main() {")
    if not marker:
        raise ValueError("example entry point missing")
    shutil.copyfile(EXAMPLE / "ledger.rt", folder / "ledger.rt")
    for name, (diagnostic, body) in BAD.items():
        source = folder / f"{name}.rt"
        source.write_text(prefix + marker + "\n    let mut book = Ledger::new(7);\n" + body + "\n}\n")
        result = subprocess.run([HERE / "compile.sh", source, folder / name],
                                capture_output=True, text=True, timeout=180)
        if result.returncode != 1 or diagnostic not in result.stderr or (folder / name).exists():
            raise ValueError(f"{name}: expected {diagnostic}, got {result.returncode}: {result.stderr}")
    print(f"ledger passed both generators, {len(BAD)} invalid programs rejected")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
