#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the arithmetic functions using Rattle's prover and the core contracts."""
import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOGIC = runpy.run_path(str(ROOT / "rattle/compiler/backend/arm64/logic.py"))


def prove(compiler, tree, work, target, sources=HERE, *, pure=None):
    # The native Linux host uses one thread for the Rattle side of the
    # foreign interface. Both Linux targets use the Linux logic libraries.
    linux = target == "aarch64-linux"
    logic_target = "x86_64-linux" if linux else target

    if linux:
        import resource
        _, hard = resource.getrlimit(resource.RLIMIT_STACK)
        resource.setrlimit(resource.RLIMIT_STACK, (64 << 20, hard))
        identity = runpy.run_path(str(HERE / "host_id.py"))["compiler_id"]
        initial = identity(compiler)

    def step(kind, name, path, args, negative=False):
        if linux and identity(compiler) != initial:
            raise ValueError("the AnTT host or Rattle compiler changed during verification")
        command = [compiler, kind, "--target", target, "--threads", "1" if linux else "2", "--crate-name", name,
                   "--library-crates", "core", "--output", path, *args]
        limit = 360
        if linux:
            limit = 5400 if kind == "contracts" else 1800
        start = time.monotonic()
        print(f"checking {kind} {name}", flush=True)
        try:
            proc = subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"{kind} {name} exceeded {error.timeout}s") from None
        if linux and identity(compiler) != initial:
            raise ValueError("the AnTT host or Rattle compiler changed during verification")
        if negative:
            if proc.returncode != 1 or "has goals that its tactic doesn't prove" not in proc.stderr:
                raise ValueError(f"expected an unsolved goal: {proc.stderr[-1500:]}")
        elif proc.returncode:
            raise ValueError(f"{kind} {name} exited {proc.returncode}: {proc.stderr[-1500:]}")
        print(kind, name, "refused mutation" if negative else "passed",
              f"in {time.monotonic() - start:.1f}s", flush=True)

    hashes = work / "hashes"
    hashes.write_text(LOGIC["hashes"](str(tree), required=True, target=logic_target))
    libraries = ["--logic-hashes", hashes]
    for name, folder in LOGIC["libraries"](logic_target):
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
    fixtures = {
        "witness": [("a.wrapping_add(b)", "a.wrapping_sub(b)")],
        "wordmath": [("a.wrapping_sub(b)", "a.wrapping_add(b)"),
                     ("a.wrapping_mul(b)", "a.wrapping_sub(b)"),
                     ("if a < b", "if b < a")],
        "chains": [("a.wrapping_add(a)", "a.wrapping_add(b)"),
                   ("a.wrapping_sub(b)", "a.wrapping_add(b)"),
                   ("a.wrapping_mul(b)", "a.wrapping_add(b)"),
                   ("if a < b", "if b < a")],
    }
    if pure is not None:
        # Reuse only this invocation's checked core. Keep each declaration
        # in its own crate, including when two variants use the same name.
        declarations = (pure,) if isinstance(pure, bytes) else tuple(pure)
        if not declarations:
            raise ValueError("no declarations to check")
        for index, declaration in enumerate(declarations):
            folder = work / f"case{index}"
            folder.mkdir()
            source = folder / "verified.rt"
            source.write_bytes(declaration + b"\nfn main() {}\n")
            step("theorem", "verified", folder / "verified.answer",
                 [*libraries, source, "--interface", work / "core.interface",
                  "--contracts", work / "core.contracts", "--antt", f"Lib.antt={tactic}"])
        return
    for name, changes in fixtures.items():
        body, marker, _ = (sources / f"{name}.rt").read_text().partition("#[unconfined]\nfn main()")
        if not marker or "ensures value" not in body:
            raise ValueError(f"unexpected source for {name}")
        source = work / f"{name}.rt"
        args = [*libraries, source, "--interface", work / "core.interface",
                "--contracts", work / "core.contracts", "--antt", f"Lib.antt={tactic}"]
        source.write_text(body + "fn main() {}\n")
        step("theorem", name, work / f"{name}.answer", args)
        for before, after in changes:
            if body.count(before) != 1:
                raise ValueError(f"missing expression in {name}: {before}")
            source.write_text(body.replace(before, after) + "fn main() {}\n")
            step("theorem", name, work / "negative", args, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("tree", type=Path, help="prepared Rattle source tree with matching logic")
    parser.add_argument("--target", choices=("aarch64-macos", "x86_64-linux", "aarch64-linux"), default="aarch64-macos")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        prove(args.compiler.resolve(), args.tree.resolve(), Path(tmp), args.target)
