#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check retained file expansions with a native compiler and its own interfaces."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


LIBS = "core,os,access,global,alloc,heap,std"
SOURCE = """
pub fn text() -> &'static str { include_str!("opaque.txt") }
pub fn both() -> (&'static [u8], &'static [u8]) {
    (include_bytes!("private.bin"), include_bytes!("private.bin"))
}
"""


class FileExpansions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root / "lib.rt"
        self.output = root / "test.rtb"
        self.side = root / "test.rtb.files.json"
        (root / "opaque.txt").write_text("hidden_text")
        (root / "private.bin").write_bytes(b"hidden_bytes\xff")

    def compile(self, source, *, threads=1, enabled=True, step="bodies", error=None, flags=()):
        self.source.write_text(source)
        args = [build / "rattle", step, "--target", "aarch64-macos",
                "--library-crates", LIBS, "--crate-name", "app",
                "--threads", str(threads), "--output", self.output, *flags]
        for crate in LIBS.split(","):
            for ext in ("interface", "codegen-interface"):
                args.extend(["--" + ext, build / f"{crate}.{ext}"])
        if enabled:
            args.append("--body-files-json")
            if step == "bodies":
                self.side.write_text("stale")
        proc = subprocess.run([*args, self.source], capture_output=True, timeout=60)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
            self.assertFalse(self.side.exists())
            return
        self.assertEqual(proc.returncode, 0, proc.stderr[:600])
        self.assertEqual(self.side.exists(), enabled)
        if enabled:
            data = self.side.read_bytes()
            for private in (b"hidden_text", b"hidden_bytes", b"opaque.txt", b"private.bin",
                            str(self.source.parent).encode()):
                self.assertNotIn(private, data)
            return json.loads(data)

    def test_reads(self):
        self.compile(SOURCE, enabled=False)
        baseline = self.output.read_bytes()
        for workers in (1, 2, 4):
            report = self.compile(SOURCE, threads=workers, flags=("--body-env-json",))
            self.assertEqual(self.output.read_bytes(), baseline)
            self.assertEqual(json.loads(self.output.with_suffix(".rtb.env.json").read_bytes())["count"], 0)
            self.assertEqual(report, dict(
                version=1, scope="retained-header-expansions",
                crate="app", target="aarch64-macos", tests=False, count=3,
                truncated=False, unresolved_owner=False, whole_program=False,
                frames=[dict(crate="app", path="app::text", include_str=1, include_bytes=0),
                        dict(crate="app", path="app::both", include_str=0, include_bytes=2)]))

    def test_prefetch(self):
        report = self.compile("""
        // include_bytes!("private.bin")
        #[cfg(test)]
        pub fn off() -> &'static str { include_str!("opaque.txt") }
        pub fn clean() {}
        """)
        self.assertEqual((report["count"], report["frames"], report["whole_program"]), (0, [], False))

    def test_nested_module(self):
        sub = self.source.parent / "child.rt"
        sub.write_text('pub fn active() -> &\'static str { include_str!("./opaque.txt") }')
        report = self.compile("pub mod child;")
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["frames"][0]["path"], "app::child::active")

    def test_macro(self):
        report = self.compile("""
        macro_rules! read { () => { include_str!("opaque.txt") }; }
        pub fn via_macro() -> &'static str { read!() }
        """)
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["frames"][0]["include_str"], 1)

    def test_generated_name(self):
        # Prefetch the literal in a comment. Only the macro asks for its value.
        report = self.compile("""
        // include_str!("opaque.txt")
        macro_rules! read { ($m:ident) => { $m!("opaque.txt") }; }
        pub fn generated() -> &'static str { read!(include_str) }
        """)
        self.assertEqual(report["frames"], [
            dict(crate="app", path="app::generated", include_str=1, include_bytes=0)])

    def test_ambiguous_owner(self):
        report = self.compile("""
        pub struct X;
        impl X {
            pub fn a() -> &'static str { include_str!("opaque.txt") }
            pub fn b() -> &'static str { include_str!("opaque.txt") }
        }
        """)
        self.assertTrue(report["unresolved_owner"])
        self.assertEqual(report["frames"], [
            dict(crate=None, path=None, include_str=2, include_bytes=0)])

    def test_linux_dependency(self):
        # Each invocation observes only its own expansions. A clean caller
        # must not make the dependency's reads disappear from the evidence.
        root = self.source.parent
        library = Path(__file__).resolve().parents[1] / "rattle/library/core/src/lib.rt"
        helper, app = root / "helper.rt", root / "app.rt"
        helper.write_text('pub fn text() -> &\'static str { include_str!("opaque.txt") }')
        app.write_text("pub fn run() -> &'static str { helper::text() }")
        for name, source, deps in (("core", library, ()), ("helper", helper, ("core",)),
                                   ("app", app, ("core", "helper"))):
            flags = ["--target", "x86_64-linux", "--library-crates", LIBS,
                     "--crate-name", name, "--threads", "2"]
            for dep in deps:
                flags.extend(["--interface", root / f"{dep}.rti",
                              "--codegen-interface", root / f"{dep}.rtc"])
            subprocess.run([build / "rattle", "interface", *flags, "--output", root / f"{name}.rti",
                            "--codegen-output", root / f"{name}.rtc", source], check=True, timeout=60)
            if name == "core":
                continue
            subprocess.run([build / "rattle", "bodies", *flags, "--body-files-json",
                            "--output", root / f"{name}.rtb", source], check=True, timeout=60)
            report = json.loads((root / f"{name}.rtb.files.json").read_bytes())
            self.assertEqual((report["crate"], report["target"]), (name, "x86_64-linux"))
            self.assertFalse(report["whole_program"])
            self.assertEqual(report["count"], 1 if name == "helper" else 0)
            if name == "helper":
                self.assertEqual(report["frames"][0]["path"], "helper::text")

    def test_missing(self):
        self.compile("pub fn f() {}", step="interface", error=b"only `bodies`")
        self.compile('pub fn f() -> &\'static str { include_str!("absent.txt") }', error=b"needs a UTF-8 file")

    def test_bound(self):
        source = ''.join(f'pub fn f{i}() -> &\'static str {{ include_str!("opaque.txt") }}\n'
                         for i in range(4096))
        report = self.compile(source)
        self.assertEqual(report["count"], 4096)
        self.assertFalse(report["truncated"])
        self.assertEqual({f["path"] for f in report["frames"]}, {f"app::f{i}" for i in range(4096)})
        self.assertEqual(report, self.compile(source, threads=4))
        more = self.compile(source + SOURCE, threads=4)
        self.assertTrue(more["truncated"])
        self.assertEqual(len(more["frames"]), 4096)


if __name__ == "__main__":
    build = Path(sys.argv.pop(1)).resolve()
    unittest.main()
