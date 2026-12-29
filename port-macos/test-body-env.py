#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run with python3 test-body-env.py BUILD after a native.py rattle build."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SOURCE = """pub fn first() -> &'static str { env!("MODE") }
pub fn second() -> (Option<&'static str>, Option<&'static str>) {
    (option_env!("ABSENT"), option_env!("ABSENT"))
}
macro_rules! read { ($m:ident) => { $m!("EMPTY") }; }
pub fn third() -> Option<&'static str> { read!(option_env) }
"""
FLAGS = ["--env", "app/MODE=opaque_sentinel", "--env", "app/EMPTY="]
LIBS = "core,os,access,global,alloc,heap,std"


class BodyEnvironmentTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root / "lib.rt"
        self.output = root / "test.rtb"
        self.side = root / "test.rtb.env.json"

    def compile(self, source, flags=(), threads=1, enabled=True, step="bodies", error=None):
        self.source.write_text(source)
        self.side.unlink(missing_ok=True)
        self.output.unlink(missing_ok=True)
        args = [build / "rattle", step, "--target", "aarch64-macos",
                "--library-crates", LIBS, "--crate-name", "app",
                "--threads", str(threads), "--output", self.output, *flags]
        for crate in LIBS.split(","):
            for ext in ("interface", "codegen-interface"):
                args.extend(["--" + ext, build / f"{crate}.{ext}"])
        if enabled:
            args.append("--body-env-json")
            if step == "bodies":
                self.side.write_text("stale")
        proc = subprocess.run([*args, self.source], capture_output=True, timeout=60)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
            self.assertFalse(self.side.exists())
            return
        self.assertEqual(proc.returncode, 0, proc.stderr[:500])
        self.assertEqual(self.side.exists(), enabled)
        if enabled:
            data = self.side.read_bytes()
            self.assertNotIn(b"opaque_sentinel", data)
            return json.loads(data)

    def test_phases_and_workers(self):
        self.compile(SOURCE, FLAGS, enabled=False)
        baseline = self.output.read_bytes()
        absent = dict(name="ABSENT", optional=True, present=False)
        for workers in (1, 2, 4):
            report = self.compile(SOURCE, FLAGS, threads=workers)
            self.assertEqual(self.output.read_bytes(), baseline)
            self.assertEqual(report, dict(
                version=1, scope="retained-headers-and-completed-mir-expansions",
                crate="app", target="aarch64-macos", tests=False, count=4,
                truncated=False, unresolved_owner=False, whole_program=False,
                header_env_lookups=[dict(name="EMPTY", optional=True, present=True)],
                frames=[dict(batch=0, crate="app", path="app::first",
                             lookups=[dict(name="MODE", optional=False, present=True)]),
                        dict(batch=0, crate="app", path="app::second", lookups=[absent, absent])]))
        self.assertEqual(self.compile(SOURCE, FLAGS[:2])["header_env_lookups"],
                         [dict(name="EMPTY", optional=True, present=False)])

    def test_empty_and_refused(self):
        clean = "pub fn f() {}\n"
        report = self.compile(clean)
        self.assertEqual((report["count"], report["frames"], report["header_env_lookups"]), (0, [], []))
        self.assertFalse(report["whole_program"])
        self.compile(SOURCE, error=b"no variable of this name")
        self.compile(clean, step="interface", error=b"only `bodies`")
        export = self.output.with_suffix(".rtg")
        self.assertEqual(report, self.compile(clean, ["--export-output", export]))
        self.assertGreater(export.stat().st_size, 0)

    def test_batch_limit(self):
        source = "".join(f'pub fn f{i}() -> Option<&\'static str> {{ option_env!("A") }}\n'
                         for i in range(4096))
        complete = self.compile(source)
        self.assertFalse(complete["truncated"])
        self.assertEqual(complete["count"], 4096)
        self.assertEqual({f["path"] for f in complete["frames"]}, {f"app::f{i}" for i in range(4096)})
        self.assertEqual(complete, self.compile(source, threads=4))
        extra = self.compile(source + 'pub fn last() -> Option<&\'static str> { option_env!("B") }\n',
                             threads=4)
        self.assertTrue(extra["truncated"])
        self.assertEqual(extra["count"], 4096)


if __name__ == "__main__":
    build = Path(sys.argv.pop(1)).resolve()
    unittest.main()
