#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise compile.sh with a temporary source layer and stand-in compiler."""
import fcntl
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest

here = Path(__file__).resolve().parent
stub = """#!/bin/bash
set -eu
if [ "$1" = build ]; then
  echo ready
  if [ -n "${HOLD:-}" ]; then read -r line; fi
  exit 0
fi
if [ "$1" = interface ] && [ "$7" = core ]; then
  echo interface >> "$LOG"
  if [ -n "${EDIT:-}" ]; then echo edit >> library/main.rt; fi
  if [ -n "${FAIL:-}" ]; then exit 1; fi
fi
while [ "$#" -gt 0 ]; do
  case "$1" in --output|--codegen-output|--export-output) echo compiled > "$2";; esac
  shift
done
# version 1
"""


class LibraryCache(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="rattle cache ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.port = self.root / "port"
        self.build = self.port / "build"
        self.lib = self.build / "arm64/rattle/library"
        self.lib.mkdir(parents=True)
        (self.port / "seed").mkdir()
        self.manifest = self.port / "seed/crates.txt"
        self.manifest.write_text("".join(f"{name} library/main.rt\n"
                                         for name in "core os access global alloc heap std".split()))
        for name in ("compile.sh", "stdlib-cache.py"):
            shutil.copy2(here / name, self.port / name)
        self.compiler = self.build / "rattle-a64"
        self.compiler.write_text(stub)
        self.compiler.chmod(0o755)
        self.src = self.lib / "main.rt"
        self.src.write_text("first")
        self.log = self.root / "log"
        self.stamp = self.build / "std/stamp"
        self.env = dict(os.environ, LOG=str(self.log), IS_FRESH="", HOLD="", FAIL="", EDIT="")
        self.command = [self.port / "compile.sh", self.src, self.root / "demo"]

    def compile(self, count, fail=False, **extra):
        result = subprocess.run(self.command, env={**self.env, **extra},
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode != 0, fail, result.stderr)
        self.assertEqual(len(self.log.read_text().splitlines()), count)
        return result

    def test_inputs(self):
        self.compile(1)
        self.compile(1)
        old = self.src.stat()
        self.src.write_text("other")
        os.utime(self.src, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.compile(2)
        extra = self.lib / "extra.rt"
        extra.write_text("extra")
        os.utime(extra, (1, 1))
        self.compile(3)
        extra.unlink()
        self.compile(4)
        alternate = self.root / "alternate"
        alternate.write_text("third")
        os.utime(alternate, (1, 1))
        self.src.unlink()
        self.src.symlink_to(alternate)
        self.compile(5)
        same = self.stamp.stat().st_mtime_ns
        self.compiler.write_text(stub.replace("version 1", "version 2"))
        os.utime(self.compiler, ns=(same, same))
        self.compile(6)
        self.manifest.write_text(self.manifest.read_text().replace("core ", "core   "))
        self.compile(7)
        (self.build / "std/core.rto").unlink()
        self.compile(8)
        self.compile(8)

    def test_independent_of_python_environment(self):
        # Local Python startup hooks must not run on either validation path.
        marker = self.root / "startup"
        (self.root / "sitecustomize.py").write_text(
            f"with open({str(marker)!r}, 'w') as stream: stream.write('loaded')\n")
        for _ in range(2):
            self.compile(1, PYTHONPATH=str(self.root))
            self.assertFalse(marker.exists())

    def test_directory_links(self):
        modules = self.root / "external"
        modules.mkdir()
        (self.lib / "via").symlink_to(modules)
        (self.lib / "alias").symlink_to(modules)
        self.compile(1)
        source = modules / "nested.rs"
        source.write_text("first")
        self.compile(2)
        self.compile(2)
        source.write_text("other")
        self.compile(3)
        (modules / "loop").symlink_to(self.lib)
        result = self.compile(3, fail=True)
        self.assertIn(b"directory cycle", result.stderr)
        (modules / "loop").unlink()
        self.compile(3)

    def test_compiler_checker(self):
        real = self.root / "compiler"
        self.compiler.rename(real)
        self.compiler.symlink_to(real)
        checker = real.with_name("libantt_link.dylib")
        self.compile(1)
        checker.write_bytes(b"first")
        self.compile(2)
        self.compile(2)
        old = checker.stat()
        checker.write_bytes(b"other")
        os.utime(checker, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.compile(3)
        self.compile(3)
        checker.unlink()
        self.compile(4)

    def test_failed_refresh_keeps_library(self):
        self.compile(1)
        old = self.stamp.read_bytes()
        self.src.write_text("changed")
        self.compile(2, fail=True, FAIL="yes")
        self.assertEqual(self.stamp.read_bytes(), old)
        result = self.compile(3, fail=True, EDIT="yes")
        self.assertIn(b"inputs changed", result.stderr)
        self.assertEqual(self.stamp.read_bytes(), old)
        self.compile(4)
        self.compile(4)

    def test_reader_lock_through_exec(self):
        for skip in ("", "1"):
            with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  env={**self.env, "HOLD": "1", "IS_FRESH": skip}) as child:
                try:
                    self.assertTrue(select.select([child.stdout], [], [], 20)[0])
                    self.assertEqual(child.stdout.readline(), b"ready\n")
                    with (self.build / "std.lock").open("a") as lock:
                        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        fcntl.flock(lock, fcntl.LOCK_UN)
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        child.communicate(b"finish\n", timeout=5)
                        self.assertEqual(child.returncode, 0)
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    if child.poll() is None:
                        child.kill()


if __name__ == "__main__":
    unittest.main()
