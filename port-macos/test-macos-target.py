#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check target reporting and executable output with the native macOS compiler."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile


here = Path(__file__).resolve().parent
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()
tree = here / "build/arm64/rattle"


def query(*args):
    return subprocess.check_output([compiler, *args], timeout=15).decode().splitlines()


if not query("--version")[0].endswith("target aarch64-macos)"):
    raise ValueError("wrong compiler host")
if query("--print", "target-list") != ["aarch64-macos", "x86_64-linux", "x86_64-windows"]:
    raise ValueError("wrong target list or build default")
cfg = query("--print", "cfg")
if not {'target_arch="aarch64"', 'target_os="macos"', 'target_vendor="apple"'}.issubset(cfg):
    raise ValueError(f"wrong default cfg: {cfg}")

libraries = []
for line in (here / "seed/crates.txt").read_text().splitlines():
    name, root, *deps = line.split()
    libraries.append(f"{name}=" + ",".join([root, *deps]))
    if name == "std":
        break

with tempfile.TemporaryDirectory() as work:
    # The front end can list contracts for targets that this backend cannot link.
    library = Path(work) / "lib.rs"
    report = Path(work) / "contracts.jsonl"
    systems = {"aarch64-macos": "macos", "x86_64-linux": "linux", "x86_64-windows": "windows"}
    library.write_text("".join(f'#[cfg(target_os="{system}")] mod {system};\n' for system in systems.values()))
    for system in systems.values():
        (library.parent / f"{system}.rs").write_text('unsafe extern "C" { fn f(); }\n')
    for target, system in systems.items():
        report.unlink(missing_ok=True)
        subprocess.run([compiler, "contract-list", "--target", target, "--crate-name", "core",
                        "--library-crates", "core", "--output", report, library], cwd=tree, check=True, timeout=15)
        rows = [json.loads(line) for line in report.read_text().splitlines()]
        paths = [r["path"] for r in rows if r["reason"] == "function"]
        if rows[0]["target"] != target or paths != [f"core::{system}::f"]:
            raise ValueError(f"{target}: contract-list reported {rows[0]['target']} and selected {paths}")
    print("contract targets and cfg-selected declarations agree")

    root = Path(work) / "main.rs"
    root.write_text('fn main() { println!("{} {}", cfg!(target_arch = "aarch64"), cfg!(target_os = "macos")); }')
    app = Path(work) / "app"
    common = ["--unproved", "--crate-name", "app", "--output", app,
              "--library-crates", "core,os,access,heap,global,alloc,std"]
    inputs = [*libraries, f"app={root},core,std"]
    for options in ([], ["--target", "aarch64-macos"]):
        subprocess.run([compiler, "build", *common, *options, *inputs], cwd=tree, check=True, timeout=90)
        with app.open("rb") as file:
            magic, cpu, _, kind = struct.unpack("<4I", file.read(16))
        if (magic, cpu, kind) != (0xfeedfacf, 0x0100000c, 2):
            raise ValueError("expected arm64 Mach-O executable")
        run = subprocess.run([app], capture_output=True, timeout=10, check=True)
        if run.stdout != b"true true\n" or run.stderr:
            raise ValueError(f"target cfg at runtime: {run}")
        app.unlink()
    print("host, target list, cfg, default and explicit Mach-O execution passed")

    for target in ("x86_64-linux", "x86_64-windows"):
        for step, flags, sources in [("build", [], inputs), ("build", ["--incremental"], inputs),
                                     ("link", [], ["missing.object"])]:
            result = subprocess.run([compiler, step, *common, *flags, "--target", target, *sources],
                                    cwd=tree, capture_output=True, timeout=15)
            message = f"requires --target aarch64-macos for build and link, got {target}".encode()
            if result.returncode != 1 or message not in result.stderr or app.exists():
                raise ValueError(f"expected rejection before producing an executable: {result}")
        print(f"{target}: build, incremental build and link refused")
