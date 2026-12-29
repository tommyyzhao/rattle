#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise process results and suite accounting without needing Docker or a compiler."""
import itertools
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import differ
import differ_run
from differ_run import Result, read, run


def python(code, **options):
    return run([sys.executable, "-c", code], **options)


class SourceTree(unittest.TestCase):
    root = "tests/example/main.rt"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.port = self.layout("original")
        self.tests = self.port.parent / "rattle/tests"
        self.module = self.tests / "example/helper.rt"
        for name, value in (("P", self.port), ("TREE", self.port / "build/tree")):
            change = patch.object(differ, name, value)
            change.start()
            self.addCleanup(change.stop)

    def layout(self, name):
        port = self.folder / name / "port-macos"
        tree = port / "build/tree"
        tree.mkdir(parents=True)
        sources = port.parent / "rattle"
        for role in ("tests", "library", "logic", "third_party"):
            (sources / role).mkdir(parents=True)
        for role in ("tests", "library", "logic"):
            (tree / role).symlink_to(port / "../rattle" / role)
        (tree / "build").mkdir()
        (sources / "third_party/main.rt").write_text("mod helper;\nfn main() {}\n")
        (sources / "tests/example").mkdir()
        (sources / self.root).symlink_to("../../third_party/main.rt")
        (sources / "tests/example/helper.rt").write_bytes(b"before")
        return port

    def selected(self):
        return differ.inventory([self.root], source_tree=True)

    def test_relocation_aliases_and_directory_entries(self):
        original = self.selected()
        moved = self.layout("moved")
        with patch.object(differ, "P", moved), patch.object(differ, "TREE", moved / "build/tree"):
            self.assertEqual(self.selected(), original)
        main = self.tests / "example/main.rt"
        content = main.read_bytes()
        main.unlink()
        main.write_bytes(content)
        self.assertEqual(self.selected()["programs"], original["programs"])
        self.assertNotEqual(self.selected(), original)
        previous = self.selected()
        for role in ("library", "logic", "build"):
            (differ.TREE / role / "extra").write_bytes(b"")
            changed = self.selected()
            self.assertNotEqual(previous, changed)
            previous = changed

    def test_import_drift_refused_before_compilation(self):
        before = differ.inventory([self.root])
        review = self.folder / "review"
        differ.write_new(review, self.selected())
        stamp = self.module.stat()
        self.module.write_bytes(b"after!")
        os.utime(self.module, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(before, differ.inventory([self.root]))
        with patch.object(differ, "compile_pair") as compiler:
            for enabled in (True, False):
                with self.assertRaisesRegex(ValueError, "reviewed inventory"):
                    differ.compare([self.root], self.folder, source_tree=enabled, expect=review)
            compiler.assert_not_called()

    def test_import_drift_during_comparison_prevents_publication(self):
        def change(*args):
            self.module.write_bytes(b"after!")
            return "skipped"

        report = self.folder / "report"
        with patch.object(differ, "compile_pair", change):
            with self.assertRaisesRegex(ValueError, "changed during comparison"):
                differ.compare([self.root], self.folder, source_tree=True, record=report)
        self.assertFalse(report.exists())

    def test_bad_links_and_special_files(self):
        link = self.tests / "extra"
        outside = self.folder / "outside"
        outside.touch()
        for target in ("missing", "extra", ".", outside, "../../outside"):
            with self.subTest(target=target):
                link.symlink_to(target)
                with self.assertRaises((OSError, ValueError)):
                    self.selected()
                link.unlink()
        os.mkfifo(link)
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.selected()

    def test_source_alias_and_cycle(self):
        alias = self.tests / "alias"
        alias.symlink_to("example")
        previous = self.selected()
        (alias / "helper.rt").write_bytes(b"after!")
        self.assertNotEqual(previous, self.selected())
        (self.tests / "example/back").symlink_to("../alias")
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.selected()

    def test_different_discovery_tree(self):
        link = differ.TREE / "tests"
        link.unlink()
        link.mkdir()
        (link / "example").mkdir()
        (link / "example/main.rt").write_text("fn main() {}")
        with self.assertRaisesRegex(ValueError, "different directories"):
            self.selected()

    def test_ambiguous_case(self):
        alias = self.tests / "EXAMPLE"
        if alias.exists():
            self.skipTest("case-insensitive filesystem")
        alias.mkdir()
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.selected()


class Differential(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        tree = patch.object(differ, "TREE", self.folder)
        tree.start()
        self.addCleanup(tree.stop)
        for root in ("test", "ok", "skip", "diff", "other"):
            (self.folder / root).write_bytes(b"fn main() {}\n")

    def test_printer_interleavings(self):
        root = "tests/programs/printers/src/main.rt"
        legal = {b"abxy", b"axby", b"axyb", b"xaby", b"xayb", b"xyab"}
        outputs = [bytes(p) for p in itertools.permutations(b"abxy")] + [b"", b"aabxy", b"abxy!"]
        for a, b in itertools.product(outputs, repeat=2):
            self.assertEqual(differ.agree(root, Result(0, a, b""), Result(0, b, b"")),
                             a in legal and b in legal, (a, b))

    def test_ordinary_output_is_exact(self):
        for a, b in [(b"0xabcdef", b"0x123456"), (b"1ms", b"2ms"), (b"abxy", b"xyab")]:
            first = Result(0, a, a)
            self.assertFalse(differ.agree("test", first, first._replace(stdout=b)))
            self.assertFalse(differ.agree("test", first, first._replace(stderr=b)))

    def test_signal_and_shell_exit(self):
        killed = python("import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
        exited = python("raise SystemExit(143)")
        self.assertEqual((killed.returncode, exited.returncode), (-15, 143))
        self.assertFalse(differ.agree("test", killed, exited))
        self.assertFalse(differ.agree("test", killed, killed))

    def test_timeout_and_exit(self):
        late = python("import time; time.sleep(20)", timeout=0.25)
        exited = python("raise SystemExit(124)")
        self.assertIsNone(late.returncode)
        self.assertFalse(differ.agree("test", exited, late))
        self.assertFalse(differ.agree("test", late, late))
        self.assertTrue(differ.agree("test", exited, exited))

    def test_declared_panic(self):
        root = next(iter(differ.PANICS))
        marker = Result(-signal.SIGILL, b"before\n", b"panicked at main.rt:4:5:\nmessage\n")
        expected = (self.folder / root).parents[1] / "expected.txt"
        expected.parent.mkdir(parents=True)
        expected.write_bytes(marker.stdout)
        with patch.object(differ, "TREE", self.folder):
            self.assertTrue(differ.agree(root, marker, marker))
            self.assertFalse(differ.agree("other", marker, marker))
            for bad in (marker._replace(returncode=132), marker._replace(stderr=b""),
                        marker._replace(stdout=b""), Result(0, marker.stdout, b"")):
                self.assertFalse(differ.agree(root, bad, bad))

    def test_guest_protocol(self):
        script = self.folder / "t7"
        script.write_text("#!/bin/sh\nprintf 'ok\\n'\nprintf 'warning\\n' >&2\nexit 124\n")
        script.chmod(0o755)
        subprocess.run([sys.executable, differ_run.__file__, self.folder, self.folder],
                       input=b'{"t7": null}', check=True, timeout=10)
        result = read(self.folder, "t7")
        self.assertEqual(result, Result(124, b"ok\n", b"warning\n"))
        self.assertFalse(differ.agree("test", result, result._replace(stderr=b"")))
        self.assertFalse(differ.agree("test", result, result._replace(stdout=b"")))
        script.write_text("#!/bin/sh\nkill -TERM $$\n")
        differ_run.collect(self.folder, self.folder, {"t7": None})
        self.assertEqual(read(self.folder, "t7"), Result(-signal.SIGTERM, b"", b""))
        with patch.object(differ_run, "run", return_value=Result(None, b"partial", b"")):
            differ_run.collect(self.folder, self.folder, {"t7": None})
        self.assertEqual(read(self.folder, "t7"), Result(None, b"partial", b""))
        record = json.loads((self.folder / "t7.json").read_text())
        for name, status in [("t6", 124), ("t7", False), ("t7", 256), ("t7", -128), ("t7", 1.0)]:
            (self.folder / "t7.json").write_text(json.dumps(dict(record, case=name, returncode=status)))
            with self.assertRaises(ValueError):
                read(self.folder, "t7")

    def test_duplicate_case_or_status_is_ambiguous(self):
        child = subprocess.run([sys.executable, differ_run.__file__, self.folder, self.folder],
                               input=b'{"t7": null, "t7": "ready"}', capture_output=True, timeout=10)
        self.assertNotEqual(child.returncode, 0)
        self.assertIn(b"duplicate key", child.stderr)
        with patch.object(differ_run, "run", return_value=Result(143, b"ok", b"")):
            differ_run.collect(self.folder, self.folder, {"t7": None})
        status = self.folder / "t7.json"
        original = status.read_text()
        for extra in ['"case":"t6"', '"returncode":-15']:
            status.write_text("{" + extra + "," + original[1:])
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                read(self.folder, "t7")

    def test_status_binds_both_streams(self):
        result = Result(0, b"\xffabc", b"warn")
        with patch.object(differ_run, "run", return_value=result):
            differ_run.collect(self.folder, self.folder, {"t7": None})
        self.assertEqual(read(self.folder, "t7"), result)
        for suffix in ("out", "err"):
            stream = self.folder / f"t7.{suffix}"
            original = stream.read_bytes()
            for changed in (original[:-1], b"X" + original[1:]):
                stream.write_bytes(changed)
                with self.assertRaises(ValueError):
                    read(self.folder, "t7")
            stream.write_bytes(original)

    def test_interrupted_replacement_cannot_reuse_old_status(self):
        with patch.object(differ_run, "run", return_value=Result(124, b"old", b"old")):
            differ_run.collect(self.folder, self.folder, {"t7": None})
        with patch.object(differ_run, "run", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                differ_run.collect(self.folder, self.folder, {"t7": None})
        with self.assertRaises(FileNotFoundError):
            read(self.folder, "t7")

    def test_interrupted_publication_leaves_no_readable_result(self):
        for cut in ("t7.err", "t7.json.tmp"):
            with patch.object(differ_run, "run", return_value=Result(124, b"old", b"old")):
                differ_run.collect(self.folder, self.folder, {"t7": None})
            # Block the next write after one or both streams have changed.
            blocked = self.folder / cut
            blocked.unlink(missing_ok=True)
            blocked.mkdir()
            with patch.object(differ_run, "run", return_value=Result(143, b"new", b"new")):
                with self.assertRaises(OSError):
                    differ_run.collect(self.folder, self.folder, {"t7": None})
            blocked.rmdir()
            self.assertFalse((self.folder / "t7.json").exists())
            with self.assertRaises(FileNotFoundError):
                read(self.folder, "t7")

    def test_guest_ready_and_term(self):
        script = self.folder / "t0"
        script.write_text(f"#!{sys.executable}\nimport signal, sys\n"
                          "signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(number))\n"
                          "print('ready', flush=True)\nsignal.pause()\n")
        script.chmod(0o755)
        subprocess.run([sys.executable, differ_run.__file__, self.folder, self.folder],
                       input=json.dumps({"t0": "ready\n"}).encode(), check=True, timeout=10)
        self.assertEqual(read(self.folder, "t0"), Result(15, b"ready\n", b""))

    def test_missing_executable_or_result(self):
        with self.assertRaises(FileNotFoundError):
            run([self.folder / "absent"])
        with self.assertRaises(FileNotFoundError):
            read(self.folder, "t0")

    def test_no_coverage(self):
        report = self.folder / "report"
        with patch.object(differ, "linux") as guest, patch.object(differ, "compile_pair", return_value="rejected"):
            for roots in ([], ["test"]):
                with self.assertRaises(SystemExit) as error:
                    differ.compare(roots, self.folder, record=report)
                self.assertNotEqual(error.exception.code, 0)
            guest.assert_not_called()
        self.assertEqual(json.loads(report.read_bytes())["results"], {"test": {"status": "skipped"}})

    def test_reviewed_inventory_is_exact(self):
        path = self.folder / "selection"
        selected = differ.inventory(["test", "ok"])
        self.assertEqual(selected, differ.inventory(["ok", "test"]))
        differ.write_new(path, selected)
        with self.assertRaises(FileExistsError):
            differ.write_new(path, selected)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            differ.inventory(["ok", "ok"])
        with patch.object(differ, "compile_pair") as compiler:
            with self.assertRaisesRegex(ValueError, "reviewed inventory"):
                differ.compare(["other", "diff"], self.folder, expect=path)
            (self.folder / "ok").write_bytes(b"fn main() { changed(); }\n")
            with self.assertRaisesRegex(ValueError, "reviewed inventory"):
                differ.compare(["test", "ok"], self.folder, expect=path)
            compiler.assert_not_called()

    def test_fixture_changes_alter_selection(self):
        for root, fixture in ((differ.SIGNALS, "output"), (next(iter(differ.PANICS)), "expected.txt")):
            source = self.folder / root
            source.parent.mkdir(parents=True)
            source.write_bytes(b"fn main() {}\n")
            expected = source.parents[1] / fixture
            expected.write_bytes(b"before\n")
            old = differ.inventory([root])
            expected.write_bytes(b"after\n")
            self.assertNotEqual(old, differ.inventory([root]))

    def test_guest_result_cannot_move_between_selections(self):
        program = self.folder / "t0"
        program.write_text("#!/bin/sh\necho ok\n")
        program.chmod(0o755)
        request = dict(root="test", selection_sha256="a"*64, program_sha256=differ.digest(program), ready=None)
        subprocess.run([sys.executable, differ_run.__file__, self.folder, self.folder],
                       input=json.dumps({"t0": request}).encode(), check=True, timeout=10)
        self.assertEqual(read(self.folder, "t0", request), Result(0, b"ok\n", b""))
        with self.assertRaisesRegex(ValueError, "expected a guest request"):
            read(self.folder, "t0")
        for change in (dict(root="other"), dict(selection_sha256="b"*64), dict(ready="ready\n"),
                       dict(program_sha256="c"*64)):
            with self.assertRaisesRegex(ValueError, "request mismatch"):
                read(self.folder, "t0", dict(request, **change))
        program.write_text("#!/bin/sh\nexit 0\n")
        with self.assertRaisesRegex(ValueError, "changed guest executable"):
            differ_run.collect(self.folder, self.folder, {"t0": request})
        self.assertFalse((self.folder / "t0.json").exists())

    def test_suite_status(self):
        def compile_pair(root, name, out):
            if root == "skip":
                return "rejected"
            for side in ("mac", "x86"):
                path = out / side / name
                path.write_text("#!/bin/sh\necho ok\n" + ("echo error >&2\n" if root == "diff" and side == "x86" else ""))
                path.chmod(0o755)

        def guest(out, cases):
            self.assertEqual(list(cases), ["t0"])
            differ_run.collect(out / "x86", out / "results", cases)

        with patch.object(differ, "compile_pair", compile_pair), patch.object(differ, "linux", guest):
            for roots, status in [(["ok"], 0), (["diff"], 1), (["ok", "skip"], 1)]:
                with tempfile.TemporaryDirectory() as folder:
                    report = Path(folder) / "report"
                    selected = Path(folder) / "selection"
                    differ.write_new(selected, differ.inventory(roots))
                    self.assertEqual(differ.compare(roots, Path(folder), expect=selected, record=report), status)
                    data = json.loads(report.read_bytes())
                    self.assertIs(data["matched_expectation"], True)
                    self.assertEqual(data["selection_sha256"], differ.digest(selected))
                    self.assertEqual(data["selection"], differ.inventory(roots))
                    self.assertEqual(set(data["results"]), set(roots))
                    for root in roots:
                        row = data["results"][root]
                        self.assertEqual(row["status"], {"ok": "same", "diff": "different", "skip": "skipped"}[root])
                        if root != "skip":
                            for side in ("mac", "x86"):
                                self.assertEqual(row[side]["program_sha256"], differ.digest(Path(folder) / side / "t0"))
                            self.assertEqual(row["mac"]["stderr_sha256"] == row["x86"]["stderr_sha256"], root == "ok")

    def test_invalidated_comparison_has_no_report(self):
        def compile_pair(root, name, out):
            for side in ("mac", "x86"):
                path = out / side / name
                path.write_text("#!/bin/sh\nexit 0\n")
                path.chmod(0o755)

        def guest(out, cases):
            differ_run.collect(out / "x86", out / "results", cases)
            if fault == "extra":
                (out / "results/t1.json").write_text("{}")
            elif fault == "missing":
                (out / "results/t0.json").unlink()
            else:
                (self.folder / "ok").write_bytes(b"changed")

        with patch.object(differ, "compile_pair", compile_pair), patch.object(differ, "linux", guest):
            for fault in ("extra", "missing", "source"):
                with tempfile.TemporaryDirectory() as folder:
                    report = Path(folder) / "report"
                    with self.assertRaises(ValueError):
                        differ.compare(["ok"], Path(folder), record=report)
                    self.assertFalse(report.exists())

    def test_container_failure(self):
        error = subprocess.CalledProcessError(125, ["docker"])
        with patch.object(subprocess, "run", side_effect=error) as child:
            with self.assertRaises(subprocess.CalledProcessError):
                differ.linux(self.folder, {"t0": None})
            self.assertTrue(child.call_args.kwargs["check"])


if __name__ == "__main__":
    unittest.main()
