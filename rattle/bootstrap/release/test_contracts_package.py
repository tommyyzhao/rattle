# SPDX-License-Identifier: Apache-2.0
"""Exercise the real release script and packer with small stand-ins for both compiler builds."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(sys.platform == "linux", "release.sh requires the Linux build tools")
class ContractPackages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.tree = root / "rattle"
        release = self.tree / "bootstrap/release"
        (release / "examples-windows").mkdir(parents=True)
        (self.tree / "build/notices").mkdir(parents=True)
        shutil.copy(HERE.parent / "release.sh", release.parent)
        shutil.copy(HERE / "pack.py", release)
        for name in ("build.sh", "build.cmd", "hello-linux.rt", "hello-windows.rt",
                     "README-linux.md", "README-windows.md", "examples-windows/demo.rt"):
            (release / name).touch()
        for name in ("LICENSE", "NOTICE", "host.dll"):
            (root / name).touch()
        compiler = self.tree / "build/rattle"
        compiler.touch(mode=0o755)
        (release / "make-std.sh").write_text('mkdir -p "$2"\ncp linux.jsonl "$2/contracts.jsonl"\n')
        (release.parent / "windows.sh").write_text("""set -eu
mkdir -p "$OUT/std"
touch "$OUT/rattle.exe" "$OUT/rattle_host.dll"
for crate in core os access heap global alloc std; do
  touch "$OUT/std/$crate".{interface,codegen-interface,object,bodies}
done
if [ -f windows.jsonl ]; then cp windows.jsonl "$OUT/std/contracts.jsonl"; fi
""")
        for target in ("linux", "windows"):
            (self.tree / (target + ".jsonl")).write_bytes(
                b'{"reason":"function","owner":{"kind":"trait"},"path":"core::Trait::' + target.encode() + b'"}\n')

    def package(self, rounds="2", *, path=None):
        return subprocess.run(
            ["bash", "bootstrap/release.sh", "--windows", "../host.dll"], cwd=self.tree,
            env=dict(PATH=path or os.environ["PATH"], COMMIT="1" * 40, SOURCE_DATE_EPOCH="1700000000", ROUNDS=rounds,
                     WORK=str(self.tree / "build/work")),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)

    def test_both_archives_preserve_their_own_export_and_record_its_digest(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("2 rounds gave the same bytes", result.stdout)
        for target in ("windows", "linux"):
            with self.subTest(target=target):
                folder = "rattle-x86_64-" + target
                archive = self.tree / "build/release" / folder
                names = ("std/contracts.jsonl", "SHA256SUMS", "BUILD-INFO.md")
                if target == "windows":
                    with zipfile.ZipFile(archive.with_suffix(".zip")) as z:
                        files = {p: z.read(folder + "/" + p) for p in names}
                else:
                    with tarfile.open(archive.with_suffix(".tar.gz")) as t:
                        files = {p: t.extractfile(folder + "/" + p).read() for p in names}
                expected = (self.tree / (target + ".jsonl")).read_bytes()
                self.assertEqual(files["std/contracts.jsonl"], expected)
                line = hashlib.sha256(expected).hexdigest().encode() + b" *std/contracts.jsonl"
                for record in ("SHA256SUMS", "BUILD-INFO.md"):
                    self.assertIn(line, files[record].splitlines())

    def test_single_round_makes_no_comparison_claim(self):
        result = self.package(rounds="1")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("no archive comparison", result.stdout)
        with tarfile.open(self.tree / "build/release/rattle-x86_64-linux.tar.gz") as archive:
            info = archive.extractfile("rattle-x86_64-linux/BUILD-INFO.md").read()
        self.assertIn(b"no archive comparison", info)
        self.assertNotIn(b"with no patch", info)

    def test_license_scan_error_stops_publication(self):
        broken = self.tree / "find"
        broken.write_text('#!/bin/sh\nif [ -d rattle/bootstrap ]; then echo "scan failed" >&2; exit 10; fi\n'
                          f'exec "{shutil.which("find")}" "$@"\n')
        broken.chmod(0o755)
        result = self.package(path=str(self.tree) + os.pathsep + os.environ["PATH"])
        self.assertIn("scan failed", result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(list((self.tree / "build/release").iterdir()), [])

    def assert_no_publication(self):
        result = self.package()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("contracts.jsonl", result.stdout)
        self.assertEqual(list((self.tree / "build/release").iterdir()), [])

    def test_missing_windows_export_stops_publication(self):
        (self.tree / "windows.jsonl").unlink()
        self.assert_no_publication()

    def test_reused_work_directory_does_not_contribute_files_to_either_archive(self):
        stale = []
        for round_number in (1, 2):
            for target in ("linux", "windows"):
                std = self.tree / f"build/work/round{round_number}/rattle-x86_64-{target}/std"
                std.mkdir(parents=True)
                stale.append(std / "obsolete.rti")
                stale[-1].write_bytes(b"old interface")
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout)
        out = self.tree / "build/release"
        with tarfile.open(out / "rattle-x86_64-linux.tar.gz") as tar:
            self.assertNotIn("rattle-x86_64-linux/std/obsolete.rti", tar.getnames())
        with zipfile.ZipFile(out / "rattle-x86_64-windows.zip") as z:
            self.assertNotIn("rattle-x86_64-windows/std/obsolete.rti", z.namelist())
        for path in stale:
            self.assertEqual(path.read_bytes(), b"old interface")

    def test_empty_windows_export_stops_publication(self):
        (self.tree / "windows.jsonl").write_bytes(b"")
        self.assert_no_publication()

    def test_empty_linux_export_stops_publication(self):
        (self.tree / "linux.jsonl").write_bytes(b"")
        self.assert_no_publication()


if __name__ == "__main__":
    unittest.main()
