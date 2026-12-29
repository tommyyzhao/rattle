# SPDX-License-Identifier: Apache-2.0
"""Run body-report tests against a native build and its own interfaces."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


LIBS = "core,os,access,global,alloc,heap,std"


class BodyReportTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root / "lib.rt"
        self.output = root / "test.rtb"

    def compile(self, source, flags=(), *, threads=1, enabled=True, step="bodies", error=None):
        self.source.write_text(source)
        self.output.unlink(missing_ok=True)
        side = self.output.with_suffix(f".rtb.{self.report}.json")
        side.unlink(missing_ok=True)
        args = [self.build / "rattle", step, "--target", "aarch64-macos",
                "--library-crates", LIBS, "--crate-name", "app",
                "--threads", str(threads), "--output", self.output, *flags]
        for crate in LIBS.split(","):
            for ext in ("interface", "codegen-interface"):
                args.extend(["--" + ext, self.build / f"{crate}.{ext}"])
        if enabled:
            args.append(f"--body-{self.report}-json")
            if step == "bodies":
                side.write_text("stale")
        proc = subprocess.run([*args, self.source], capture_output=True, timeout=60)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
            self.assertFalse(side.exists())
            return
        self.assertEqual(proc.returncode, 0, proc.stderr[:600])
        self.assertTrue(self.output.is_file())
        self.assertEqual(side.exists(), enabled)
        if enabled:
            data = side.read_bytes()
            for marker in self.private:
                self.assertNotIn(marker, data)
            return json.loads(data)
