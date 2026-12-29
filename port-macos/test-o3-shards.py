#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check shard accounting without invoking either generator."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from o3_shards import assigned, canonical, digest, plan, record, verify


class Coverage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.run = {"schema": "rattle.check-o3.v1", "revision": "a", "filter": "first", "shards": 2,
                    "programs": {"c": "3", "a": "1", "b": "2"}, "tools": {"compiler": "abc"}}
        self.even = [("a", "same"), ("c", "same")]
        self.odd = [("b", "same")]

    def complete(self):
        record(self.folder, self.run, 1, self.odd)
        record(self.folder, self.run, 0, self.even)

    def test_exact_partition(self):
        for n in range(1, 10):
            roots = [str(i) for i in range(n)]
            for count in range(1, n + 1):
                run = dict(self.run, programs=dict.fromkeys(reversed(roots)), shards=count)
                groups = [assigned(run, i) for i in range(count)]
                self.assertTrue(all(groups))
                self.assertEqual(sorted(name for group in groups for name in group), roots)
        self.complete()
        verify(self.folder, self.run)
        with self.assertRaises(FileExistsError):
            record(self.folder, self.run, 0, self.even)

    def test_empty_and_duplicate_discovery(self):
        root = self.folder / "main.rt"
        root.write_text("fn main() {}")
        for roots, count in [([], 1), ([root], 2), ([root, root], 1), ([root], 0)]:
            with self.assertRaises(ValueError):
                plan(self.folder, self.folder, roots, "", count)

    def test_failed_or_misassigned_results_are_never_recorded(self):
        for row in [("c", "skipped"), ("c", "DIFFERS"), ("b", "same"), ("a", "same")]:
            with self.assertRaises(ValueError):
                record(self.folder, self.run, 0, [self.even[0], row])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_missing_extra_or_substituted_receipt(self):
        record(self.folder, self.run, 0, self.even)
        with self.assertRaises(ValueError):
            verify(self.folder, self.run)
        record(self.folder, self.run, 1, self.odd)
        extra = self.folder / "old.json"
        extra.write_bytes((self.folder / "1.json").read_bytes())
        with self.assertRaises(ValueError):
            verify(self.folder, self.run)
        extra.unlink()
        path = self.folder / "0.json"
        doc = json.loads(path.read_bytes())
        doc["results"][1] = doc["results"][0]
        path.write_bytes(canonical(doc))
        with self.assertRaises(ValueError):
            verify(self.folder, self.run)

    def test_one_shard_from_another_build(self):
        record(self.folder, self.run, 0, self.even)
        for change in [dict(revision="b"), dict(filter="other"), dict(tools={"compiler": "xyz"}),
                       dict(programs=dict(self.run["programs"], a="changed"))]:
            record(self.folder, dict(self.run, **change), 1, self.odd)
            with self.assertRaises(ValueError):
                verify(self.folder, self.run)
            (self.folder / "1.json").unlink()

    def test_source_tree_receipts_bind_modules_and_overlay(self):
        repo = self.folder.resolve()
        port = repo / "port-macos"
        tree = port / "build/arm64/rattle"
        tests = repo / "rattle/tests"
        for path in (tests, repo / "rattle/third_party", tree / "library", tree / "logic", tree / "build"):
            path.mkdir(parents=True)
        main = tests / "main.rt"
        main.write_text("fn main() {}")
        folder = repo / "receipts"

        def current(enabled=True):
            # Stand in for the absent compiler and artifacts only.
            with patch("o3_shards.digest", side_effect=lambda p: digest(p) if p.exists() else "tool"), \
                    patch("o3_shards.subprocess.check_output", return_value="rev"):
                return plan(port, tests, [main], "", 1, source_tree=enabled)

        record(folder, current(), 0, [("main.rt", "same")])
        verify(folder, current())
        with self.assertRaises(ValueError):
            verify(folder, current(False))
        for path in (tests / "helper.rt", tree / "library/extra.rt", tree / "build/generated.rt"):
            path.write_text("changed")
            with self.assertRaises(ValueError):
                verify(folder, current())
            path.unlink()


if __name__ == "__main__":
    unittest.main()
