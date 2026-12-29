# SPDX-License-Identifier: Apache-2.0
"""Source identity in the AnTT macOS package, without building the Rust programs."""
import contextlib
import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock

import antt_macos_package as package

COMMIT = "0123456789abcdef0123456789abcdef01234567"
FORK = "https://github.com/example/rattle"
VERSION = "0.1.0-preview.3"


class Source(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for file in ("LICENSE", "NOTICE", "antt/NOTICE.md", "antt/lib/src/Lib.antt",
                     "antt/docs/first-proof/antt-project.json", "bin/antt", "bin/antt-core"):
            path = self.root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        first = self.root / "antt/docs/first-proof/src"
        first.mkdir()
        (first / "Lib.antt").write_text("plus_zero (suc n) = ap suc (plus_zero n)\n")
        (self.root / "notes").write_text("fixture\n")
        self.env = dict(COMMIT=COMMIT, VERSION=VERSION, SOURCE_REPOSITORY=FORK,
                        NOTES=str(self.root / "notes"), SOURCE_DATE_EPOCH="1700000000",
                        VERSION_LINE=f"antt {VERSION}+{COMMIT[:12]} (build test)")

    def pack(self, folder="out", head=COMMIT):
        out = self.root / folder
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(package, "ROOT", self.root), \
                mock.patch.object(package, "crate_licenses"), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(package.subprocess, "check_output", return_value=head + "\n"):
            package.pack(self.root / "bin", out)
        return out / "antt-aarch64-macos.tar.gz"

    def test_source_and_repeatability(self):
        fork = self.pack()
        self.assertEqual(fork.read_bytes(), self.pack("again").read_bytes())
        for repo in (FORK, "https://github.com/rattle-foundation/rattle"):
            self.env["SOURCE_REPOSITORY"] = repo
            archive = self.pack("source")
            with tarfile.open(archive) as tar:
                version = tar.extractfile("antt-aarch64-macos/VERSION").read().decode()
                info = tar.extractfile("antt-aarch64-macos/BUILD-INFO.md").read().decode()
            self.assertEqual(version, f"version {VERSION}\ncommit {COMMIT}\nrepository {repo}\n")
            self.assertIn(f"| Source | commit `{COMMIT}` of {repo} |", info)
        self.assertNotEqual(fork.read_bytes(), archive.read_bytes())

    def test_source_required(self):
        del self.env["SOURCE_REPOSITORY"]
        with self.assertRaisesRegex(SystemExit, "SOURCE_REPOSITORY"):
            self.pack()
        for repo in ("", "rattle", "https://github.com/user/..", FORK + "/tree/main", FORK + "\nother"):
            self.env["SOURCE_REPOSITORY"] = repo
            with self.subTest(repo=repo), self.assertRaisesRegex(SystemExit, "SOURCE_REPOSITORY"):
                self.pack()

    def test_wrong_checkout_even_with_the_same_short_id(self):
        with self.assertRaisesRegex(SystemExit, "HEAD"):
            self.pack(head=COMMIT[:12] + "f" * 28)

    def test_wrong_binary_stamp(self):
        for line in ("", "antt 1.2.3+" + COMMIT[:12], f"antt {VERSION}+abcdef123456",
                     f"antt {VERSION}+{COMMIT[:12]}0"):
            self.env["VERSION_LINE"] = line
            with self.subTest(line=line), self.assertRaisesRegex(SystemExit, "VERSION_LINE"):
                self.pack()
