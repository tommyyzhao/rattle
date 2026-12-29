#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


contracts = runpy.run_path(str(Path(__file__).with_name("stdlib-contracts.py")))


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.here = self.layer("checkout")
        self.enterContext(mock.patch.dict(contracts["export"].__globals__, HERE=self.here))
        trait = "core::Check"
        self.method = dict(reason="function", path=trait + "::check", name="check",
                           owner=dict(kind="trait", trait=trait),
                           parameters=[dict(name="self", pattern="self", mode="value", type={})],
                           clauses=[dict(inherited=False, text="ok")],
                           contract_from=None, clauses_complete=True)
        self.impl = dict(self.method, path="std::impl::check", clauses=[],
                         owner=dict(kind="impl", trait=trait + "<T>"),
                         contract_from=self.method["path"], clauses_complete=False)
        for crate in contracts["LIBRARY"].split(","):
            self.write(crate)
        self.write("core", self.method)
        self.write("std", self.impl)

    def layer(self, name):
        here = self.root / name / "port-macos"
        (here / "seed").mkdir(parents=True)
        shutil.copyfile(Path(__file__).parent / "seed/crates.txt", here / "seed/crates.txt")
        for crate in contracts["LIBRARY"].split(","):
            folder = here / "build/arm64/rattle/library" / crate / "src"
            folder.mkdir(parents=True)
            source = here.parent / "rattle/library" / crate / "src"
            source.mkdir(parents=True)
            (source / "lib.rt").write_text("mod alias;\n")
            (source / "alias.rt").symlink_to("../one.rt")
            for target in ("one.rt", "two.rt"):
                (source.parent / target).write_bytes(b"fn f() {}\n")
            for path in source.iterdir():
                (folder / path.name).symlink_to(path)
        return here

    def write(self, crate, *functions):
        # A single type can be mentioned in multiple streams.
        rows = [dict(reason="crate", crate=crate, target="aarch64-macos", tests=False, unconfined=False),
                dict(reason="type", path="core::Option", hidden_fields=False), *functions,
                dict(reason="contracts-finished", crate=crate, types=1, functions=len(functions),
                     clauses=sum(c["inherited"] is False for f in functions for c in f["clauses"]))]
        path = self.root / (crate + ".jsonl")
        path.write_text("".join(json.dumps(dict(row, version=1)) + "\n" for row in rows))

    def inspect(self):
        return contracts["inspect_library"](self.root)

    def test_cross_crate(self):
        exports = self.inspect()
        self.assertEqual(exports["std"]["incomplete_functions"], 1)
        self.assertEqual(exports["access"]["functions"], 0)
        self.assertEqual(exports["std"]["sha256"],
                         hashlib.sha256((self.root / "std.jsonl").read_bytes()).hexdigest())
        self.write("core", dict(self.method, clauses=[]))
        self.inspect()

    def test_complete_method_before_and_after_its_declaration(self):
        complete = dict(self.impl, path="core::impl::check", clauses_complete=True,
                        clauses=[dict(inherited=True, text="ok")])
        for first in (True, False):
            def pair(impl):
                return (impl, self.method) if first else (self.method, impl)

            self.write("core", *pair(complete))
            self.assertEqual(self.inspect()["core"]["functions"], 2)
            for changed in (dict(complete, parameters=[]),
                            dict(complete, clauses=[dict(inherited=True, text="different")])):
                self.write("core", *pair(changed))
                with self.assertRaisesRegex(ValueError, "contract differs"):
                    self.inspect()
                # Even an earlier mismatch must not mask a malformed later stream.
                self.write("std", self.impl, self.impl)
                with self.assertRaisesRegex(ValueError, "duplicate function"):
                    self.inspect()
                self.write("std", self.impl)
        self.write("core", self.method, complete, self.method)
        with self.assertRaisesRegex(ValueError, "duplicate function"):
            self.inspect()

    def build_inputs(self):
        build = self.root / "build"
        build.mkdir()
        for name in ("rattle", "libantt_link.dylib"):
            (build / name).write_bytes(b"tool")
        for crate in contracts["LIBRARY"].split(","):
            for kind in ("interface", "codegen-interface"):
                (build / f"{crate}.{kind}").write_bytes(crate.encode())
        return build

    def snapshot(self, build, name):
        folder = self.root / name
        folder.mkdir()
        for source in self.root.glob("*.jsonl"):
            shutil.copyfile(source, folder / source.name)
        with mock.patch("subprocess.check_output", return_value="rattle"), mock.patch("subprocess.run"):
            contracts["export"](build, folder)
        return folder

    def test_trait_change_reaches_unchanged_implementation(self):
        build = self.build_inputs()
        old = self.snapshot(build, "old")
        self.write("core", dict(self.method, clauses=[dict(inherited=False, text="changed")]))
        new = self.snapshot(build, "new")
        self.assertEqual((old / "std.jsonl").read_bytes(), (new / "std.jsonl").read_bytes())
        diff = contracts["compare"](old, new)
        self.assertEqual(diff["changed_streams"], ["core"])
        self.assertEqual([(r["path"], r["change"], r["changed_declarations"]) for r in diff["records"]],
                         [(self.method["path"], "modified", []),
                          (self.impl["path"], "inherited", [self.method["path"]])])
        for label, folder in [("old", old), ("new", new)]:
            self.assertEqual(diff[label + "_manifest_sha256"],
                             hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest())

    def test_replacement_and_reordering(self):
        build = self.build_inputs()
        other = dict(self.impl, path="std::other::check")
        self.write("std", self.impl, other)
        old = self.snapshot(build, "old")
        self.write("std", other, self.impl)
        reordered = contracts["compare"](old, self.snapshot(build, "reordered"))
        self.assertEqual(reordered["records"], [])
        self.assertEqual(reordered["changed_streams"], ["std"])
        self.assertTrue(reordered["stream_details"]["std"]["order_only"])
        self.assertTrue(reordered["review_required"])
        self.write("std", self.impl, dict(other, path="std::second::check"))
        replaced = contracts["compare"](old, self.snapshot(build, "replaced"))
        self.assertEqual([(r["path"], r["change"]) for r in replaced["records"]],
                         [("std::other::check", "removed"), ("std::second::check", "added")])

    def test_header_lookup_review(self):
        build = self.build_inputs()
        stream = self.root / "core.jsonl"
        first, middle = stream.read_bytes().split(b"\n", 1)
        absent = dict(name="MODE", optional=True, present=False)
        present = dict(absent, present=True)

        def snapshot(name, **fields):
            header = dict(json.loads(first), **fields)
            stream.write_bytes(json.dumps(header).encode() + b"\n" + middle)
            return self.snapshot(build, name)

        def details(old, new):
            diff = contracts["compare"](old, new)
            self.assertTrue(diff["review_required"])
            self.assertEqual(diff["records"], [])
            detail = diff["stream_details"]["core"]
            self.assertFalse(detail["order_only"])
            self.assertEqual(detail["header_fields_changed"], ["header_env_lookups"])
            return detail["header_env"]

        empty = snapshot("empty", header_env_lookups=[])
        for i, value in enumerate([{}, {"header_env_lookups": None},
                                   {"header_env_lookups": [dict(absent, present=0)]}]):
            delta = details(snapshot(f"unknown{i}", **value), empty)
            self.assertFalse(delta["old_available"])
            self.assertTrue(delta["new_available"])
            for key in ("order_only", "added", "removed"):
                self.assertIsNone(delta[key])
        twice = snapshot("twice", header_env_lookups=[absent, absent])
        self.assertEqual(details(empty, twice)["added"], [dict(absent, count=2)])
        once = snapshot("once", header_env_lookups=[absent])
        self.assertEqual(details(twice, once)["removed"], [dict(absent, count=1)])
        both = snapshot("both", header_env_lookups=[absent, present])
        reverse = snapshot("reverse", header_env_lookups=[present, absent])
        self.assertTrue(details(both, reverse)["order_only"])
        self.assertEqual(details(twice, both)["added"], [dict(present, count=1)])
        self.assertFalse(details(twice, both)["order_only"])

    def test_metadata_changes_do_not_display_values(self):
        build = self.build_inputs()
        old = self.snapshot(build, "old")
        stream = self.root / "core.jsonl"
        lines = stream.read_bytes().split(b"\n")
        lines[0] = json.dumps(dict(json.loads(lines[0]), extension="private-value")).encode()
        lines[-2] = json.dumps(dict(json.loads(lines[-2]), extra=None)).encode()
        stream.write_bytes(b"\n".join(lines))
        (build / "global.interface").write_bytes(b"change")
        diff = contracts["compare"](old, self.snapshot(build, "new"))
        self.assertNotIn("private-value", json.dumps(diff))
        self.assertEqual(diff["manifest_fields_changed"], ["crates", "interfaces_sha256"])
        self.assertEqual(diff["changed_interfaces"], ["global.interface"])
        detail = diff["stream_details"]["core"]
        self.assertEqual(detail["header_fields_changed"], ["extension"])
        self.assertEqual(detail["footer_fields_changed"], ["extra"])
        self.assertFalse(detail["order_only"])
        self.assertEqual(diff["records"], [])
        raw = old / "manifest.json"
        copy = self.root / "reserialized"
        shutil.copytree(old, copy)
        (copy / raw.name).write_bytes(raw.read_bytes() + b"\n")
        diff = contracts["compare"](old, copy)
        self.assertTrue(diff["review_required"])
        self.assertTrue(diff["manifest_serialization_only"])

    def test_comparison_exit_status_and_stale_manifest(self):
        build = self.build_inputs()
        old = self.snapshot(build, "old")
        (build / "rattle").write_bytes(b"changed tool")
        new = self.snapshot(build, "new")

        def run(folder):
            return subprocess.run([sys.executable, contracts["__file__"], "--compare", old, folder],
                                  capture_output=True, timeout=10)

        equal = run(old)
        self.assertEqual(equal.returncode, 0, equal.stderr)
        self.assertFalse(json.loads(equal.stdout)["review_required"])
        changed = run(new)
        self.assertEqual(changed.returncode, 1, changed.stderr)
        self.assertEqual(json.loads(changed.stdout)["manifest_fields_changed"], ["compiler_sha256"])
        self.assertEqual(json.loads(changed.stdout)["changed_streams"], [])
        self.assertTrue(json.loads(changed.stdout)["review_required"])
        stream = new / "core.jsonl"
        stream.write_bytes(stream.read_bytes().replace(b'"ok"', b'"no"'))
        invalid = run(new)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn(b"manifest does not match", invalid.stderr)
        self.assertEqual(invalid.stdout, b"")

    def test_invalid_manifest_never_compares_equal_to_itself(self):
        folder = self.snapshot(self.build_inputs(), "old")
        manifest = folder / "manifest.json"
        original = manifest.read_bytes()
        for bad in (original.replace(b'"version": 2', b'"version": 2, "version": 2'),
                    original.replace(b'"functions": 1', b'"functions": true'),
                    original.replace(b'"functions": 1', b'"functions": NaN'),
                    original.replace(b'"compiler_version": "rattle"', b'"compiler_version": ""')):
            self.assertNotEqual(bad, original)
            manifest.write_bytes(bad)
            with self.assertRaises(ValueError):
                contracts["compare"](folder, folder)

    def test_source_inventory_is_required_and_legacy_exports_need_review(self):
        folder = self.snapshot(self.build_inputs(), "old")
        manifest = folder / "manifest.json"
        data = json.loads(manifest.read_bytes())
        hashes = data.pop("sources_sha256")
        self.assertEqual(set(hashes), set(contracts["LIBRARY"].split(",")))
        for invalid in (None, {}, {**hashes, "extra": hashes["core"]}, {**hashes, "core": "bad"}):
            manifest.write_text(json.dumps(dict(data, sources_sha256=invalid)))
            with self.assertRaises(ValueError):
                contracts["compare"](folder, folder)
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "source inventory"):
            contracts["compare"](folder, folder)
        manifest.write_text(json.dumps(dict(data, version=1)))
        report = contracts["compare"](folder, folder)
        self.assertIsNone(report["changed_sources"])
        self.assertTrue(report["review_required"])

    def test_dangling_or_cyclic_source_link_fails_export(self):
        build = self.build_inputs()
        alias = self.here.parent / "rattle/library/core/src/alias.rt"
        for target in ("missing.rt", "alias.rt"):
            alias.unlink()
            alias.symlink_to(target)
            with self.assertRaises(ValueError):
                self.snapshot(build, target)
            self.assertFalse((self.root / target / "manifest.json").exists())

    def test_missing_or_substituted_dependency_interface(self):
        folder = self.snapshot(self.build_inputs(), "old")
        manifest = folder / "manifest.json"
        data = json.loads(manifest.read_bytes())
        hashes = data["interfaces_sha256"]
        missing = hashes.pop("core.codegen-interface")
        for invalid in (hashes, {**hashes, "extra.codegen-interface": missing}):
            manifest.write_text(json.dumps(dict(data, interfaces_sha256=invalid)))
            with self.assertRaisesRegex(ValueError, "interface inventory"):
                contracts["compare"](folder, folder)

    def test_repeated_foreign_type_is_scoped_to_its_stream(self):
        build = self.build_inputs()
        old = self.snapshot(build, "old")
        stream = self.root / "access.jsonl"
        stream.write_bytes(stream.read_bytes().replace(b'"hidden_fields": false', b'"hidden_fields": true'))
        diff = contracts["compare"](old, self.snapshot(build, "new"))
        self.assertEqual(diff["records"], [dict(crate="access", reason="type", path="core::Option",
                                                change="modified", changed_declarations=[])])

    def test_manifest_covers_exactly_the_interfaces_passed_to_the_compiler(self):
        build = self.build_inputs()
        with mock.patch("subprocess.check_output", return_value="rattle"), mock.patch("subprocess.run") as run:
            contracts["export"](build, self.root)
            used = {path for call in run.call_args_list for arg, path in zip(call.args[0], call.args[0][1:])
                    if arg in ("--interface", "--codegen-interface")}
            self.assertEqual(len(used), 12)
            manifest = self.root / "manifest.json"
            before = json.loads(manifest.read_bytes())
            self.assertEqual(before["interfaces_sha256"],
                             {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in used})
            (build / "core.codegen-interface").write_bytes(b"edit")
            contracts["export"](build, self.root)
            after = json.loads(manifest.read_bytes())
            self.assertEqual(before["crates"], after["crates"])
            self.assertNotEqual(before["interfaces_sha256"], after["interfaces_sha256"])

    def test_source_identity_survives_relocation_but_tracks_links_and_contents(self):
        build = self.build_inputs()
        old = self.snapshot(build, "old")
        with mock.patch.dict(contracts["export"].__globals__, HERE=self.layer("relocated")):
            moved = self.snapshot(build, "moved")
        self.assertFalse(contracts["compare"](old, moved)["review_required"])
        alias = self.here.parent / "rattle/library/core/src/alias.rt"
        alias.unlink()
        alias.symlink_to("../two.rt")
        changed = self.snapshot(build, "retargeted")
        alias.unlink()
        alias.write_bytes(b"fn f() {}\n")
        regular = self.snapshot(build, "regular")
        alias.write_bytes(b"fn g() {}\n")
        edited = self.snapshot(build, "edited")
        for a, b in ((old, changed), (changed, regular), (regular, edited)):
            with self.subTest(before=a.name, after=b.name):
                diff = contracts["compare"](a, b)
                self.assertTrue(diff["review_required"])
                self.assertEqual(diff["changed_streams"], [])
                self.assertEqual(diff["changed_sources"], ["core"])

    def test_changed_source_prevents_publication(self):
        self.check_change(self.here.parent / "rattle/library/core/one.rt")

    def test_changed_interface_prevents_publication(self):
        self.check_change(self.root / "build/core.interface")

    def check_change(self, changed):
        build = self.build_inputs()
        output = self.root / "published"

        def compile_crate(argv, **kwargs):
            path = argv[argv.index("--output") + 1]
            path.write_bytes((self.root / path.name).read_bytes())
            if path.name == "std.jsonl":
                changed.write_bytes(b"edit")

        with mock.patch("sys.argv", ["export", str(build), str(output)]), \
                mock.patch("subprocess.check_output", return_value="rattle"), \
                mock.patch("subprocess.run", side_effect=compile_crate):
            with self.assertRaisesRegex(ValueError, "changed"):
                contracts["main"]()
        self.assertFalse(output.exists())

    def test_listed_clauses(self):
        impl = dict(self.impl, clauses_complete=True, clauses=[dict(inherited=True, text="ok")])
        self.write("std", impl)
        self.assertEqual(self.inspect()["std"]["clauses"], 0)
        for clauses in ([], [dict(inherited=True, text="wrong")]):
            self.write("std", dict(impl, clauses=clauses))
            with self.assertRaisesRegex(ValueError, "contract differs"):
                self.inspect()

    def test_missing_declaration(self):
        self.write("core")
        with self.assertRaisesRegex(ValueError, "missing trait"):
            self.inspect()

    def test_inconsistent_records(self):
        for changes in (dict(parameters=[]), dict(parameters=[None]), dict(contract_from=None),
                        dict(clauses=[dict(inherited=False, text=[])]), dict(clauses_complete=0),
                        dict(contract_from="core::Other::check"), dict(owner=None),
                        dict(clauses=[dict(inherited=True)]), dict(clauses=[dict(inherited=0)])):
            self.write("std", dict(self.impl, **changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.inspect()

    def test_malformed_stream(self):
        path = self.root / "std.jsonl"
        data = path.read_bytes()
        for invalid in (data[:-1], data.replace(b'"kind":', b'"kind": "impl", "kind":'),
                        data.replace(b"aarch64-macos", b"x86_64-linux"),
                        data.replace(b'"functions": 1', b'"functions": true'),
                        data.replace(b'"hidden_fields": false', b'"hidden_fields": "no"'),
                        data.replace(b'"unconfined": false', b'"unconfined": "no"')):
            path.write_bytes(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.inspect()


if __name__ == "__main__":
    unittest.main()
