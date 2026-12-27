#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the build cache without requiring a bootstrap compiler."""
from pathlib import Path
import os, subprocess, sys, tempfile, unittest

DRIVER = Path(__file__).resolve().with_name("native.py")
STUB = r'''#!/usr/bin/env python3
from pathlib import Path
import os, sys
args = sys.argv
if "--help" in args:
    print("--codegen-output")
    sys.exit()
step = args[1]
to = Path(args[args.index("--output") + 1])
if step == "link":
    to.write_bytes(b"partial")
    if os.getenv("BREAK_LINK"): sys.exit(1)
    to.write_bytes(Path(args[-1]).read_bytes())
elif step == "interface":
    to.write_bytes(Path(args[args.index("--codegen-output") - 1]).read_bytes())
    Path(args[args.index("--codegen-output") + 1]).write_bytes(b"interface")
else:
    to.write_bytes(Path(args[-1]).read_bytes())
'''

class Cache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        compiler = self.root / "compiler"
        compiler.write_text(STUB)
        compiler.chmod(0o755)
        self.env = dict(os.environ, RATTLE=str(compiler), TREE=str(self.root), RATTLE_JOBS="1")
        self.src = self.root / "src/main.rt"
        self.src.parent.mkdir()
        self.src.write_text("first")
        self.exe = self.root / "out/example"

    def build(self, steps=None, **env):
        result = subprocess.run([sys.executable, DRIVER, "out", "example", "-O3",
            "--extra", f"example={self.src}"], cwd=self.root, env={**self.env, **env},
            capture_output=True, text=True)
        if steps is None:
            self.assertNotEqual(result.returncode, 0)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f", {steps} steps,", result.stdout)

    def test_installed_image(self):
        self.build(4)
        self.build(0)
        self.exe.chmod(0o644)
        self.build(0)
        self.assertTrue(os.access(self.exe, os.X_OK))
        self.exe.write_text("damage")
        self.build(1)
        self.assertEqual(self.exe.read_text(), "first")
        self.exe.unlink()
        self.build(1)
        self.src.write_text("second")
        self.build(BREAK_LINK="yes")
        self.assertEqual(self.exe.read_text(), "first")
        self.build(1)
        self.assertEqual(self.exe.read_text(), "second")
        self.build(0)

    def test_two_workers_cover_odd_and_even_queues(self):
        for count in (4, 5):
            names = [f'part{i}' for i in range(count)]
            args = [sys.executable, DRIVER, f"out{count}", "example", "-O3"]
            for name in names:
                args += ["--extra", f"{name}={self.src}"]
            args += ["--extra", f"example={self.src}," + ",".join(names)]
            for steps in (3 * (count + 1) + 1, 0):
                result = subprocess.run(args, cwd=self.root, env={**self.env, "RATTLE_JOBS": "2"},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f", {steps} steps,", result.stdout)
                for name in names:
                    self.assertTrue((self.root / f"out{count}/{name}.object").is_file())

    def test_invalid_budget(self):
        for jobs in ("0", "-1", "bad"):
            self.build(RATTLE_JOBS=jobs)
        self.assertFalse(self.exe.exists())

if __name__ == "__main__":
    unittest.main()
