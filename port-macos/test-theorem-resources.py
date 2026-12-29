#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise actual AnTT step refusals with an Apple Silicon compiler and its matching checker."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
TREE = HERE / "build/arm64/rattle"
LOGIC = runpy.run_path(str(HERE.parent / "rattle/compiler/backend/arm64/logic.py"))
TARGET = "aarch64-macos"


class TheoremResources(unittest.TestCase):
    def run_step(self, step, name, dest, args, expected=0):
        cmd = [compiler, step, "--target", TARGET, "--threads", "2", "--crate-name", name,
               "--library-crates", "core", "--output", dest, *args]
        proc = subprocess.run(cmd, cwd=TREE, text=True, capture_output=True, timeout=300)
        self.assertEqual(proc.returncode, expected, proc.stderr[-1500:])
        return proc.stderr

    def test_limits_and_ordinary_failures(self):
        out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        hashes = out / "hashes"
        hashes.write_text(LOGIC["hashes"](str(TREE), required=True, target=TARGET))
        libraries = ["--logic-hashes", hashes]
        for name, folder in LOGIC["libraries"](TARGET):
            libraries.extend(["--logic", f"{name}={folder}"])
        logic = out / "core.logic"
        self.run_step("logic", "core", logic, libraries)
        libraries.extend(["--checked-logic", logic])
        core = Path("library/core")
        lib = core / "src/lib.rt"
        self.run_step("interface", "core", out / "core.interface", [lib])
        specs = []
        for folder, prefix in (("specs", ""), ("proofs", "../proofs/")):
            base = core / folder
            for path in sorted((TREE / base).rglob("*.antt")):
                rel = path.relative_to(TREE / base)
                if folder == "specs" or rel.parts[0] in ("Impls", "Impls.antt"):
                    specs.extend(["--antt", f"{prefix}{rel}={base / rel}"])
        self.run_step("contracts", "core", out / "core.contracts", [*libraries, lib, *specs])
        tactic = out / "Lib.antt"
        tactic.write_text("pub from native.List use lengths as default_tactic\n")
        source = out / "app.rt"
        source.write_text("fn f(x: u8) -> u8 ensures { result ≡ x } { x } fn main() {}\n")
        args = [*libraries, source, "--interface", out / "core.interface",
                "--contracts", out / "core.contracts", "--antt", f"Lib.antt={tactic}"]
        for i, limit in enumerate((1, 2, 1)):
            dest = out / f"bounded-{i}"
            step = [*args, "--step-limit", str(limit)]
            plain = self.run_step("theorem", "app", out / f"plain-{i}", step, 1)
            self.assertEqual(self.run_step("theorem", "app", dest, [*step, "--resource-json"], 1), plain)
            report = json.loads(Path(str(dest) + ".resources.json").read_bytes())
            self.assertEqual((report["version"], report["scope"], report["crate"], report["tests"]),
                             (1, "direct-theorem-errors", "app", False))
            self.assertTrue(report["limits"], report)
            for finding in report["limits"]:
                self.assertEqual((finding["cause"], finding["limit"]), ("steps", limit))
                self.assertIs(type(finding["steps"]), int)
                self.assertIs(type(finding["bytes"]), int)
        dest = out / "default"
        side = out / "default.resources.json"
        side.write_text("stale")
        self.run_step("theorem", "app", dest, [*args, "--resource-json"])
        self.assertFalse(side.exists())
        source.write_text("fn f(x: u8) -> u8 ensures { ⊥ } { x } fn main() {}\n")
        failure = self.run_step("theorem", "app", dest, [*args, "--resource-json"], 1)
        self.assertIn("has goals that its tactic doesn't prove", failure)
        self.assertEqual(json.loads(side.read_bytes())["limits"], [])
        source.write_text("fn broken(\n")
        self.run_step("theorem", "app", dest, [*args, "--resource-json"], 1)
        self.assertFalse(side.exists())


if __name__ == "__main__":
    compiler = Path(sys.argv.pop(1)).resolve() / "rattle"
    unittest.main()
