#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check linear ownership and spending authority in the ledger and budget examples."""
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "examples/handles"
RESERVATIONS = HERE / "examples/reservations.rt"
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
BAD_RESERVATIONS = {
    "double_close": ("error[moved-value]", """
        let watch = book.observe(&permit).unwrap();
        settle(&mut book, permit, true);
        close(&mut book, watch);
        close(&mut book, watch);
    """),
    "lost_observer": ("error[lost-value]", """
        let _watch = book.observe(&permit).unwrap();
        settle(&mut book, permit, true);
    """),
    "observer_spend": ("error: expected `Permit`, found `Observer`", """
        let observer = book.observe(&permit).unwrap();
        settle(&mut book, permit, false);
        settle(&mut book, observer, true);
    """),
    "double_settle": ("error[moved-value]", """
        settle(&mut book, permit, false);
        settle(&mut book, permit, true);
    """),
    "spend_after_transfer": ("error[moved-value]", """
        let next = match book.transfer(permit, 2) {
            Ok(next) => next,
            Err(original) => original,
        };
        settle(&mut book, next, true);
        settle(&mut book, permit, true);
    """),
}


def run_both(folder, main, expected):
    for flags in (["--proved"], []):
        binary = folder / (main.stem + ("-baseline" if flags else "-optimized"))
        subprocess.run([HERE / "compile.sh", *flags, main, binary], check=True, timeout=180)
        run = subprocess.run([binary], capture_output=True, check=True, timeout=15)
        if run.stdout != expected or run.stderr:
            raise ValueError(f"{main} {flags}: unexpected output {run.stdout!r} {run.stderr!r}")


def reject(folder, main, setup, cases):
    prefix, marker, _ = main.read_text().partition("fn main() {")
    if not marker:
        raise ValueError("example entry point missing")
    for name, (diagnostic, body) in cases.items():
        source = folder / f"{name}.rt"
        source.write_text(prefix + marker + "\n" + setup + "\n" + body + "\n}\n")
        result = subprocess.run([HERE / "compile.sh", source, folder / name],
                                capture_output=True, text=True, timeout=180)
        if result.returncode != 1 or diagnostic not in result.stderr or (folder / name).exists():
            raise ValueError(f"{name}: expected {diagnostic}, got {result.returncode}: {result.stderr}")


def check(folder):
    main = EXAMPLE / "main.rt"
    run_both(folder, main, b"255 generations, 0 live handles\n")
    run_both(folder, RESERVATIONS, b"18446744073709551614 0 1\n"
             b"reverse=false spent=18446744073709551615\n"
             b"reverse=true spent=18446744073709551615\n")
    shutil.copyfile(EXAMPLE / "ledger.rt", folder / "ledger.rt")
    reject(folder, main, "let mut book = Ledger::new(7);", BAD)
    for module in ("handles/ledger.rt", "budget/budget.rt"):
        (folder / module).parent.mkdir()
        shutil.copyfile(HERE / "examples" / module, folder / module)
    reject(folder, RESERVATIONS, """
        let mut book = Account::new(7, 1);
        let permit = book.reserve(0, 1, 1).unwrap();
    """, BAD_RESERVATIONS)
    print(f"ledger and reservations passed both generators, "
          f"{len(BAD) + len(BAD_RESERVATIONS)} invalid programs rejected")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
