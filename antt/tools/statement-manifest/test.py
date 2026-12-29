#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run with a built antt-core executable as the only argument."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SOURCE = (HERE / "example.core.antt").read_text(encoding="utf-8")


class StatementManifest(unittest.TestCase):
    def export(self, source=SOURCE, names=("claim", "all"), package="demo", expect=None, refused=False):
        with tempfile.TemporaryDirectory() as temp:
            paths = []
            for i, text in enumerate([source] if isinstance(source, str) else source):
                path = Path(temp) / f"test{i}.core.antt"
                path.write_bytes(text.encode())
                paths.append(path)
            command = [sys.executable, HERE / "export.py", "--checker", CHECKER, "--package", package]
            for name in names:
                command.extend(["--show", name])
            if expect is not None:
                command.extend(["--expect", expect])
            result = subprocess.run(command + paths, capture_output=True, timeout=60)
        if refused:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_order_and_identity(self):
        raw = self.export()
        doc = json.loads(raw)
        self.assertEqual(doc["schema"], "rattle.core-statements.v1")
        self.assertEqual([row["name"] for row in doc["statements"]], ["all", "claim"])
        self.assertEqual(raw, self.export(names=("all", "claim"), expect=doc["set_sha256"]))
        for item in doc["statements"]:
            self.assertEqual(hashlib.sha256(item["evidence"].encode()).hexdigest(), item["sha256"])
        for options in [dict(names=("claim",)), dict(names=("all", "claim", "mid")), dict(package="second")]:
            error = self.export(**options, expect=doc["set_sha256"], refused=True)
            self.assertIn(b"differs from the reviewed set", error)

    def test_transitive_change_and_unrelated_body(self):
        doc = json.loads(self.export())
        changed = SOURCE.replace("low = t", "low = f")
        other = json.loads(self.export(changed))
        self.assertEqual(doc["statements"][0], other["statements"][0])
        self.assertNotEqual(doc["statements"][1]["sha256"], other["statements"][1]["sha256"])
        # Check the risk explicitly. The individual claim term did not change.
        def claim_line(manifest):
            lines = manifest["statements"][1]["evidence"].splitlines()
            return next(line for line in lines if line.startswith("-- content hash of the statement of claim:"))
        self.assertEqual(claim_line(doc), claim_line(other))
        self.export(changed, expect=doc["set_sha256"], refused=True)
        unused = self.export(SOURCE.replace("unused = f", "unused = t"), expect=doc["set_sha256"])
        self.assertNotEqual(doc["inputs"], json.loads(unused)["inputs"])

    def test_green_strengthening_and_weakening(self):
        stronger = SOURCE.replace("claim : Is mid\nclaim = yes mid", "claim : (b : B) → Is b\nclaim = λ b. yes b")
        weak = json.loads(self.export())["set_sha256"]
        strong = json.loads(self.export(stronger))["set_sha256"]
        self.assertNotEqual(weak, strong)
        self.export(stronger, expect=weak, refused=True)
        self.export(expect=strong, refused=True)

    def test_cross_file_dependencies_with_repeated_short_names(self):
        base, _ = SOURCE.split("claim :", 1)
        claims = '''"left.claim" : Is mid
"left.claim" = yes mid

"right.claim" : Is f
"right.claim" = yes f
'''
        names = ("left.claim", "right.claim")
        old = json.loads(self.export([base, claims], names))
        new = json.loads(self.export([base.replace("low = t", "low = f"), claims], names))
        self.assertEqual([row["name"] for row in old["statements"]], list(names))
        self.assertNotEqual(old["statements"][0]["sha256"], new["statements"][0]["sha256"])
        self.assertEqual(old["statements"][1], new["statements"][1])
        self.export([claims, base], names, refused=True)

    def test_no_partial_manifest(self):
        self.export(names=("claim", "missing"), refused=True)
        self.export(names=("claim", "claim"), refused=True)
        self.export(SOURCE.replace("claim = yes mid", "claim = t"), refused=True)
        self.export(SOURCE.replace("low : B\nlow = t", "axiom low : B"), refused=True)


if __name__ == "__main__":
    CHECKER = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
