#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the package check with small Mach-O executables on Apple Silicon."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest


CHECK = Path(__file__).resolve().with_name("check-native-pair.py")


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
