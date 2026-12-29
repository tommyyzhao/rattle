#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock


contracts = runpy.run_path(str(Path(__file__).with_name("stdlib-contracts.py")))


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        trait = "core::Check"
        self.method = dict(reason="function", path=trait + "::check", name="check",
                           owner=dict(kind="trait", trait=trait), parameters=["self"],
                           clauses=[dict(inherited=False, text="ok")],
                           contract_from=None, clauses_complete=True)
        self.impl = dict(self.method, path="std::impl::check", clauses=[],
                         owner=dict(kind="impl", trait=trait + "<T>"),
                         contract_from=self.method["path"], clauses_complete=False)
        for crate in contracts["LIBRARY"].split(","):
            self.write(crate)
        self.write("core", self.method)
        self.write("std", self.impl)

    def write(self, crate, *functions):
        # A single type can be mentioned in multiple streams.
        rows = [dict(reason="crate", crate=crate, target="aarch64-macos", tests=False),
                dict(reason="type", path="core::Option"), *functions,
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

    def build_inputs(self):
        build = self.root / "build"
        build.mkdir()
        for name in ("rattle", "libantt_link.dylib"):
            (build / name).write_bytes(b"tool")
        for crate in contracts["LIBRARY"].split(","):
            for kind in ("interface", "codegen-interface"):
                (build / f"{crate}.{kind}").write_bytes(crate.encode())
        return build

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

    def test_changed_interface_prevents_publication(self):
        build = self.build_inputs()
        output = self.root / "published"

        def compile_crate(argv, **kwargs):
            path = argv[argv.index("--output") + 1]
            path.write_bytes((self.root / path.name).read_bytes())
            if path.name == "std.jsonl":
                (build / "core.interface").write_bytes(b"edit")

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
        for changes in (dict(parameters=[]), dict(contract_from=None), dict(clauses_complete=0),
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
                        data.replace(b'"functions": 1', b'"functions": true')):
            path.write_bytes(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.inspect()


if __name__ == "__main__":
    unittest.main()
