#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the package check with small Mach-O executables on Apple Silicon."""
import importlib.util
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


CHECK = Path(__file__).resolve().with_name("check-native-pair.py")


class Publication(unittest.TestCase):
    def test_failed_install_restores_both_files_or_their_absence(self):
        spec = importlib.util.spec_from_file_location("pair", CHECK)
        pair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pair)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, artifact = root / "compiler", root / "checker"
            source.write_bytes(b"new tool")
            artifact.write_bytes(b"new dylib")
            target = root / "build"
            target.mkdir()
            tool, library = target / "rattle-a64", target / "libantt_link.dylib"
            replace = os.replace

            def fail_second(src, dst):
                if dst == tool:
                    raise OSError("second rename")
                replace(src, dst)

            for warm in (False, True):
                if warm:
                    tool.write_bytes(b"old tool")
                    library.write_bytes(b"old dylib")
                for failure in ("staging", "rename", "installed"):
                    with self.subTest(warm=warm, failure=failure):
                        checks = [ValueError("stage")] if failure == "staging" else [None, ValueError("installed")]
                        with mock.patch.object(pair, "check", side_effect=checks), mock.patch.object(
                                os, "replace", side_effect=fail_second if failure == "rename" else replace):
                            with self.assertRaises(OSError if failure == "rename" else ValueError):
                                pair.install(tool, artifact, source)
                        self.assertEqual(set(target.iterdir()), {tool, library} if warm else set())
                        if warm:
                            self.assertEqual((tool.read_bytes(), library.read_bytes()), (b"old tool", b"old dylib"))
            with mock.patch.object(pair, "check") as check:
                pair.install(tool, artifact, source)
            self.assertEqual(check.call_count, 2)
            self.assertEqual((tool.read_bytes(), library.read_bytes()), (b"new tool", b"new dylib"))
            self.assertEqual(set(target.iterdir()), {tool, library})


@unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64", "requires Apple Silicon")
class NativePair(unittest.TestCase):
    def test_final_copy(self):
        with tempfile.TemporaryDirectory(prefix="native pair ") as directory:
            root = Path(directory).resolve()
            stage = root / "stage"
            stage.mkdir()
            compiler = stage / "rattle"
            library = stage / "libantt_link.dylib"
            artifact = root / library.name

            def build(output, source, *flags):
                subprocess.run(["clang", "-arch", "arm64", "-o", output, *flags, "-x", "c", "-"],
                               input=source, text=True, check=True)

            def verify(error=None):
                # A caller's search path must not hide the image selected in the executable.
                run = subprocess.run([sys.executable, CHECK, compiler, artifact], capture_output=True, text=True,
                                     env=dict(os.environ, DYLD_LIBRARY_PATH=str(root)))
                if error is None:
                    self.assertEqual(run.returncode, 0, run.stderr)
                else:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(error, run.stderr)

            def image(install_name, name="required", status=0):
                build(artifact, f"int {name}(void) {{ return {status}; }} int spare(void) {{ return 0; }}",
                      "-dynamiclib", "-install_name", install_name)

            def link():
                build(compiler, '#include <stdio.h>\nextern int required(void);\n'
                      'int main(void) { puts("rattle test"); return required(); }', artifact)

            relative = "@executable_path/" + library.name
            image(relative)
            link()
            shutil.copyfile(artifact, library)
            verify()
            image(relative, name="obsolete")
            verify("differs from")
            shutil.copyfile(artifact, library)
            verify("lacks _required")
            image(relative, status=7)
            shutil.copyfile(artifact, library)
            verify("status 7")
            image(str(artifact))
            link()
            shutil.copyfile(artifact, library)
            verify("expected dyld to load")
            library.unlink()
            verify("No such file")


if __name__ == "__main__":
    unittest.main()
