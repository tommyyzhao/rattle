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
        imports = "pub from native.List use lengths as default_tactic\n"
        tactic.write_text(imports)
        source = out / "app.rt"
        source.write_text("fn f(x: u8) -> u8 ensures { result ≡ x } { x } fn main() {}\n")
        args = [*libraries, source, "--interface", out / "core.interface",
                "--contracts", out / "core.contracts", "--antt", f"Lib.antt={tactic}"]
        for i, limit in enumerate((1, 2, 1)):
            dest = out / f"bounded-{i}"
            step = [*args, "--step-limit", str(limit)]
            plain = self.run_step("theorem", "app", out / f"plain-{i}", step, 1)
            both = [*step, "--resource-json", "--tactic-json"]
            self.assertEqual(self.run_step("theorem", "app", dest, both, 1), plain)
            self.assertEqual(json.loads(Path(str(dest) + ".tactics.json").read_bytes())["tactics"], [])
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
        calls = out / "default.tactics.json"
        reports = [*args, "--resource-json", "--tactic-json"]
        # The claim is true. Only the individual call's ceiling prevents
        # omega from proving it. Do not borrow the task's step count.
        claim = imports + "from Prim.Native.Nat use ℕ, ◌+◌, ◌≤◌\n" + \
            "pub bounded : (n : ℕ) → n ≤ n + 1\nbounded = omega"
        for ceiling in (1, 2, 1):
            tactic.write_text(f"{claim} steps {ceiling}\n")
            plain = self.run_step("theorem", "app", out / "plain", args, 1)
            side.write_text("stale")
            calls.write_text("stale")
            self.assertEqual(self.run_step("theorem", "app", dest, reports, 1), plain)
            report = json.loads(calls.read_bytes())
            self.assertEqual(report, dict(
                version=1, scope="direct-theorem-errors", crate="app", tests=False, error_count=1,
                tactics=[dict(error_index=0, cause="tactic-ceiling", unit="steps",
                              reported_ceiling=ceiling, effective_limit=None, used=None)]), plain)
            self.assertEqual(json.loads(side.read_bytes())["limits"], [])
        tactic.write_text(claim + "\n")
        side.write_text("stale")
        calls.write_text("stale")
        self.run_step("theorem", "app", dest, reports)
        self.assertFalse(side.exists())
        self.assertFalse(calls.exists())
        tactic.write_text(imports)
        source.write_text("fn f(x: u8) -> u8 ensures { ⊥ } { x } fn main() {}\n")
        failure = self.run_step("theorem", "app", dest, reports, 1)
        self.assertIn("has goals that its tactic doesn't prove", failure)
        self.assertEqual(json.loads(side.read_bytes())["limits"], [])
        self.assertEqual(json.loads(calls.read_bytes())["tactics"], [])
        # A directory makes one report unwritable even for a privileged test user.
        for blocked, other in ((side, calls), (calls, side)):
            with self.subTest(blocked=blocked.name):
                blocked.unlink(missing_ok=True)
                blocked.mkdir()
                other.write_text("stale")
                try:
                    diagnostic = self.run_step("theorem", "app", dest, reports, 1)
                    self.assertTrue(diagnostic.startswith(failure), diagnostic)
                    self.assertIn(f"error: can't write {blocked}", diagnostic)
                    self.assertEqual(json.loads(other.read_bytes())["error_count"], 1)
                finally:
                    blocked.rmdir()
        source.write_text("".join(f"fn f{i}(x: u8) -> u8 ensures {{ ⊥ }} {{ x }}\n" for i in range(101))
                          + "fn main() {}\n")
        truncated = self.run_step("theorem", "app", dest, reports, 1)
        self.assertEqual(truncated.count("has goals that its tactic doesn't prove"), 100)
        self.assertTrue(truncated.rstrip().endswith("found 101 errors"))
        for path in (side, calls):
            self.assertEqual(json.loads(path.read_bytes())["error_count"], 101)
        source.write_text("fn broken(\n")
        self.run_step("theorem", "app", dest, reports, 1)
        self.assertFalse(side.exists())
        self.assertFalse(calls.exists())


if __name__ == "__main__":
    compiler = Path(sys.argv.pop(1)).resolve() / "rattle"
    unittest.main()
