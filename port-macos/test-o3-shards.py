#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check shard accounting without invoking either generator."""
import json
from pathlib import Path
import tempfile
import unittest

from o3_shards import assigned, canonical, plan, record, verify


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


if __name__ == "__main__":
    unittest.main()
