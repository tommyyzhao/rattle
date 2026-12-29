#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check generated compiler inputs without running the test launcher."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
BACKEND = Path("rattle/compiler/backend/arm64")
sys.path.insert(0, str(REPO / BACKEND))
import layer


class LogicHashes(unittest.TestCase):
    def test_publish_complete_hashes_only(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work, "logic-hashes.rt")
            tree = Path(work, "tree")

            def prepare(text):
                links = {"rattle/" + layer.HASHES: str(output)}
                with mock.patch.object(layer, "wanted", return_value=links), \
                     mock.patch.object(layer.logic, "built", return_value=text):
                    layer.lay_out(str(tree), for_compiler=True)

            prepare("first")
            old = output.stat()
            prepare("first")
            self.assertEqual(output.stat().st_ino, old.st_ino)
            self.assertEqual(output.stat().st_mtime_ns, old.st_mtime_ns)
            with output.open() as reader:
                prepare("other")
                self.assertEqual(reader.read(), "first")
            self.assertEqual((tree / "rattle" / layer.HASHES).read_text(), "other")
            with mock.patch.object(layer.os, "replace", side_effect=OSError("cannot publish")):
                with self.assertRaisesRegex(OSError, "cannot publish"):
                    prepare("third")
            self.assertEqual(output.read_text(), "other")
            self.assertEqual(set(Path(work).iterdir()), {output, tree})
            saved = output.rename(Path(work, "saved"))
            output.symlink_to(saved)
            prepare("third")
            self.assertFalse(output.is_symlink())
            self.assertEqual(output.read_text(), "third")
            self.assertEqual(saved.read_text(), "other")


@unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64", "needs Apple Silicon")
class Launcher(unittest.TestCase):
    def test_compiler_uses_current_inputs_and_keeps_last_good_output(self):
        with tempfile.TemporaryDirectory() as work:
            repo = Path(work)
            here = repo / BACKEND
            shutil.copytree(REPO / BACKEND / "gate", here / "gate")
            (repo / "rattle/logic").mkdir()
            (here / "over").mkdir()
            (here / "over/absent").write_text("")
            calls = Path("rattle/compiler/backend/runtime/src/calls.rt")
            for path in (calls, Path("port-macos/rattle-arm64/src/runtime.c")):
                (repo / path).parent.mkdir(parents=True)
                shutil.copy2(REPO / path, repo / path)

            def prepare():
                with mock.patch.multiple(layer, repo=str(repo), here=str(here), over=str(here / "over")):
                    links = layer.wanted("aarch64-macos", for_compiler=True)
                return Path(links["rattle/compiler/cli/src/launcher.hex"])

            launcher = prepare()
            original = launcher.read_bytes()
            # A restored call table can have the same size and timestamp as the previous one.
            table = repo / calls
            old = table.stat()
            data = table.read_text()
            self.assertIn('("read", 0,', data)
            self.assertIn('("write", 1,', data)
            swapped = data.replace('("read", 0,', '("read", 1,').replace('("write", 1,', '("write", 0,')
            table.write_text(swapped)
            os.utime(table, ns=(old.st_atime_ns, old.st_mtime_ns))
            changed = prepare().read_bytes()
            self.assertNotEqual(original, changed, "reused a launcher with the old call table")
            installed = launcher.stat().st_mtime_ns
            self.assertEqual(prepare().stat().st_mtime_ns, installed)
            launcher.write_bytes(b"stale")
            self.assertEqual(prepare().read_bytes(), changed)

            def fail(command, **kwargs):
                Path(command[-1]).write_bytes(b"partial")
                raise subprocess.CalledProcessError(1, command)

            with mock.patch.object(layer.subprocess, "run", side_effect=fail):
                with self.assertRaises(subprocess.CalledProcessError):
                    prepare()
            self.assertEqual(launcher.read_bytes(), changed)


if __name__ == "__main__":
    unittest.main()
