#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the arithmetic function in isolation using the seed's prover and core contracts."""
import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOGIC = runpy.run_path(str(ROOT / "rattle/compiler/backend/arm64/logic.py"))


def prove(compiler, tree, work, target):
    def step(kind, name, path, args, negative=False):
        command = [compiler, kind, "--target", target, "--threads", "2", "--crate-name", name,
                   "--library-crates", "core", "--output", path, *args]
        proc = subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=360)
        if negative:
            if proc.returncode != 1 or "has goals that its tactic doesn't prove" not in proc.stderr:
                raise ValueError(f"expected an unsolved goal: {proc.stderr[-1500:]}")
        elif proc.returncode:
            raise ValueError(proc.stderr[-1500:])
        print(kind, name, "refused mutation" if negative else "passed", flush=True)

    hashes = work / "hashes"
    hashes.write_text(LOGIC["hashes"](str(tree), required=True, target=target))
    libraries = ["--logic-hashes", hashes]
    for name, folder in LOGIC["libraries"](target):
        libraries.extend(["--logic", f"{name}={folder}"])
    logic = work / "core.logic"
    step("logic", "core", logic, libraries)
    libraries.extend(["--checked-logic", logic])
    core = Path("library/core")
    lib = core / "src/lib.rt"
    step("interface", "core", work / "core.interface", [lib])
    specs = []
    for folder, prefix in (("specs", ""), ("proofs", "../proofs/")):
        base = core / folder
        for path in sorted((tree / base).rglob("*.antt")):
            rel = path.relative_to(tree / base)
            if folder == "specs" or rel.parts[0] in ("Impls", "Impls.antt"):
                specs.extend(["--antt", f"{prefix}{rel}={base / rel}"])
    step("contracts", "core", work / "core.contracts", [*libraries, lib, *specs])
    tactic = work / "Lib.antt"
    tactic.write_text("pub from native.List use lengths as default_tactic\n")
    # Exclude argument parsing and printing. Keep the tested function verbatim.
    body, marker, _ = (HERE / "witness.rt").read_text().partition("#[unconfined]\nfn main()")
    if not marker or body.count("a.wrapping_add(b)") != 1 or "ensures value" not in body:
        raise ValueError("unexpected arithmetic witness")
    source = work / "witness.rt"
    args = [*libraries, source, "--interface", work / "core.interface",
            "--contracts", work / "core.contracts", "--antt", f"Lib.antt={tactic}"]
    for bad in (False, True):
        text = body.replace("a.wrapping_add(b)", "a.wrapping_sub(b)") if bad else body
        source.write_text(text + "fn main() {}\n")
        step("theorem", "witness", work / ("negative" if bad else "answer"), args, bad)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("tree", type=Path, help="prepared Rattle source tree with matching logic")
    parser.add_argument("--target", choices=("aarch64-macos", "x86_64-linux"), default="aarch64-macos")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        prove(args.compiler.resolve(), args.tree.resolve(), Path(tmp), args.target)
