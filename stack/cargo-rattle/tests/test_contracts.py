# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle contracts` (rattle/docs/CONTRACTS-JSON.md).

The compiler is the stand-in of test_build. What it writes for `contract-list` is the list that the real one
writes for rattle/tests/unproved/contract_list, whose own test keeps it true, or a few lines made from it. So a
key that the compiler renames fails here too. Nothing needs the real compiler.

Run: python3 -m unittest discover -s tests -v
"""

import copy
import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, Fake
from test_cargo_rattle import SCRIPT, cargo_rattle

REAL = (Path(SCRIPT).resolve().parents[2] / "rattle/tests/unproved/contract_list/expected.jsonl")
LINES = [json.loads(line) for line in REAL.read_text(encoding="utf-8").split("\n") if line]
BY_PATH = {line["path"]: line for line in LINES if line["reason"] == "function"}
NEXT = "core::iter::iterator::Iterator::next"


def listed(*paths, crate="hello"):
    """What the compiler writes for a crate that has just these functions."""
    functions = [BY_PATH[path] for path in paths]
    direct = [c for f in functions for c in f["clauses"] if c["inherited"] is False]
    end = dict(LINES[-1], crate=crate, types=0, functions=len(paths), clauses=len(direct))
    return [dict(LINES[0], crate=crate), *copy.deepcopy(functions), end]


def trait_method(path, *clauses, parameters=()):
    line = copy.deepcopy(BY_PATH["one_of_each::Score::score"])
    line.update(path=path, clauses=[
        {"kind": kind, "name": None, "starred": False, "text": text, "values": {}, "inherited": False,
         "at": {"file": "src/there.rt", "line": 3}} for kind, text in clauses])
    line["parameters"] = [dict(line["parameters"][0], name=name) for name in parameters]
    return line


class Lister(Fake):
    """Writes for each crate the list that `lists` has for it."""

    def __init__(self):
        super().__init__()
        self.lists = {}
        self.refusal = ""

    def __call__(self, command, cwd):
        if command[1] != "contract-list":
            return super().__call__(command, cwd)
        self.calls.append((list(command), Path(cwd)))
        if self.refusal:
            return 1, "", self.refusal
        name = command[command.index("--crate-name") + 1]
        default = listed(crate=name)
        default[0]["tests"] = "--tests" in command
        text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in self.lists.get(name, default))
        out = Path(cwd) / command[command.index("--output") + 1]
        out.write_bytes(text.encode("utf-8"))
        return 0, "", ""


class Case(Base):
    def setUp(self):
        super().setUp()
        self.fake = Lister()
        mock.patch.object(cargo_rattle, "run_compiler", self.fake).start()

    def contracts(self, folder, *argv):
        return self.run_in(folder, "contracts", "--compiler", str(self.compiler), *argv)

    def json(self, folder, *argv):
        code, out, err = self.contracts(folder, "--message-format", "json", *argv)
        self.assertTrue(out.isascii())
        lines = [json.loads(line) for line in out.splitlines()]
        self.assertEqual({line["version"] for line in lines}, {1})
        self.assertEqual([line["reason"] for line in lines].count("contracts-finished"), 1)
        self.assertEqual(lines[-1]["reason"], "contracts-finished")
        self.assertEqual(lines[-1]["exit_status"], code, err)
        return code, lines, err


class ContractsTests(Case):
    def test_the_whole_list_of_the_real_compiler_passes_through(self):
        folder = self.project()
        self.fake.lists["hello"] = [dict(line, crate="hello") if "crate" in line and line["reason"] != "type" else line
                                    for line in LINES]
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(lines[1:-1], LINES[1:-1])
        first, end = lines[0], lines[-1]
        self.assertEqual({k: first[k] for k in LINES[0] if k != "crate"}, {k: v for k, v in LINES[0].items() if k != "crate"})
        self.assertEqual((first["package"], first["package_version"], first["kind"], first["settings"]),
                         ("hello", "0.1.0", "bin", {}))
        self.assertEqual((end["crates"], end["errors"], end["message"]), (1, 0, None))
        inventory = end["implementation_scan"]["crates"][0]
        self.assertEqual(inventory["files"], first["files"])
        self.assertEqual([f["at"] for f in inventory["functions"]],
                         [row["at"] for row in LINES if row["reason"] == "function"])
        for key in ("types", "functions", "clauses"):
            self.assertEqual(end[key], LINES[-1][key], key)

    def test_it_asks_for_interfaces_and_for_no_body_or_proof(self):
        folder = self.two_crates()
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual([line["crate"] for line in lines if line["reason"] == "crate"], ["app_a", "app_b", "app"])
        self.assertEqual(set(self.fake.steps()), {"interface", "contract-list"})
        self.assertEqual([c[c.index("--crate-name") + 1] for c in self.fake.commands("interface")], ["app_a", "app_b"])
        last = self.fake.commands("contract-list")[-1]
        below = [Path(last[i + 1]).name for i, word in enumerate(last) if word == "--interface"]
        self.assertEqual(below[-2:], ["app_a.rti", "app_b.rti"])
        self.assertIn("std.rti", below)
        self.assertNotIn("--tests", last)
        self.assertEqual(list((folder / "target/check").glob("*.jsonl")), [])

    def test_tests_and_the_crate_that_is_asked_for(self):
        folder = self.two_crates()
        code, lines, err = self.json(folder, "--tests", "--bin", "app")
        self.assertEqual(code, 0, err)
        self.assertEqual([line["crate"] for line in lines if line["reason"] == "crate"], ["app"])
        self.assertEqual(["--tests" in c for c in self.fake.commands("contract-list")], [False, False, True])

    def test_source_reads_cover_dependencies_even_when_only_the_binary_is_listed(self):
        folder = self.two_crates()
        for name in ("app_a", "app_b", "app"):
            self.fake.lists[name] = listed(crate=name)
            self.fake.lists[name][0].update(built_in_reads=[], included_files=[])
        call = {"macro": "option_env", "text": 'option_env!("INTERNAL_KEY")',
                "in_rules_of": "mode", "at": None}
        self.fake.lists["app_a"][0].update(built_in_reads=[call, call], included_files=["src/foo.txt"])
        code, lines, err = self.json(folder, "--bin", "app")
        self.assertEqual(code, 0, err)
        self.assertEqual([row["crate"] for row in lines[:-1]], ["app"])
        scan = lines[-1]["read_scan"]
        self.assertEqual(scan["scope"], "contract-list-source")
        self.assertIs(scan["complete"], False)
        a, b, app = scan["crates"]
        self.assertEqual([row["crate"] for row in (a, b, app)], ["app_a", "app_b", "app"])
        self.assertEqual(a["calls"], [{"macro": "option_env", "in_rules_of": "mode", "at": None}] * 2)
        self.assertEqual(a["included_files"], ["src/foo.txt"])
        self.assertEqual(app["calls"], [])
        self.assertNotIn("INTERNAL_KEY", json.dumps(lines))

    def test_empty_and_unavailable_source_reads_are_distinct(self):
        folder = self.project()
        self.fake.lists["hello"] = listed()
        header = self.fake.lists["hello"][0]
        for reads, expected in (([], []), (None, None), ([{}], None)):
            header["built_in_reads"] = reads
            code, lines, err = self.json(folder)
            self.assertEqual(code, 0, err)
            scan = lines[-1]["read_scan"]
            self.assertIs(scan["complete"], False)
            self.assertEqual(scan["crates"][0]["calls"], expected)

    def test_implementation_scan_keeps_dependency_declarations_separate_from_abi(self):
        folder = self.two_crates()
        manifest = folder / "Rattle.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["crates"]["app_a"]["unproved"] = ["io-error"]
        data["crates"]["app_b"]["proved"] = False
        manifest.write_text(json.dumps(data), encoding="utf-8")
        rows = listed("one_of_each::getpid", crate="app_a")
        rows[0].update(marks=["total"], unconfined=True)
        rows[1].update(header="private header", path="app_a::getpid")
        for kind, abi in (("linked", "Rattle"), ("intrinsic", None), ("system_call", None), ("written", "C")):
            rows.insert(-1, dict(rows[1], path="app_a::" + kind, implementation=kind, extern=abi,
                                 from_macro=kind == "written", marks=["partial"] if kind == "written" else [],
                                 clauses=[]))
        rows[-1]["functions"] = 5
        self.fake.lists["app_a"] = rows
        self.fake.lists["app_b"] = listed("one_of_each::impl-Iterator-for-Countdown::next", crate="app_b")
        self.fake.lists["app"] = listed("one_of_each::midpoint", crate="app")
        self.fake.lists["app"][0]["tests"] = True
        self.fake.lists["app"][1]["test_only"] = True
        for target in ("x86_64-linux", "aarch64-macos"):
            for records in self.fake.lists.values():
                records[0]["target"] = target
            code, lines, err = self.json(folder, "--bin", "app", "--tests")
            self.assertEqual(code, 0, err)
            self.assertEqual((lines[-1]["crates"], lines[-1]["functions"]), (1, 1))
            scan = lines[-1]["implementation_scan"]
            self.assertEqual(scan["scope"], "contract-list-headers")
            self.assertIs(scan["complete"], False)
            a, b, app = scan["crates"]
            self.assertEqual([(c["crate"], c["target"], c["tests"]) for c in scan["crates"]],
                             [("app_a", target, False), ("app_b", target, False), ("app", target, True)])
            self.assertEqual((a["package"], a["package_version"], a["kind"]), ("app", "0.1.0", "lib"))
            self.assertEqual(a["settings"], {"unproved": ["io-error"]})
            self.assertEqual(b["settings"], {"proved": False})
            self.assertEqual((a["marks"], a["unconfined"]), (["total"], True))
            self.assertEqual([(f["implementation"], f["extern"]) for f in a["functions"]],
                             [("foreign", "C"), ("linked", "Rattle"), ("intrinsic", None),
                              ("system_call", None), ("written", "C")])
            written = a["functions"][-1]
            self.assertEqual((written["marks"], written["from_macro"], written["body_location"]),
                             (["partial"], True, False))
            inherited = b["functions"][0]
            self.assertEqual((inherited["contract_from"], inherited["clauses_complete"]), (NEXT, False))
            self.assertIs(app["functions"][0]["test_only"], True)
            self.assertNotIn("private header", json.dumps(lines))
            self.assertNotIn("clauses", a["functions"][0])

    def test_dependency_locations_preserve_shared_files_and_raw_declaration_paths(self):
        folder = self.two_crates()
        rows = listed("one_of_each::getpid", crate="app_a")
        files = [{"path": "./shared.rs", "module": "app_a::a"},
                 {"path": "./shared.rs", "module": "app_a::b"},
                 {"path": "./type/match.rs", "module": "app_a::type::match"}]
        rows[0]["files"] = [dict(f, text="private source") for f in files]
        place = dict(file="./shared.rs", line=1, column=21, end_line=1, end_column=28,
                     byte_start=20, byte_end=27)
        paths = ["app_a::a::f", "app_a::b::f", "app_a::r#type::r#match::f"]
        rows[1:-1] = [dict(rows[1], path=path, clauses=[], at=dict(place, file=f["path"], text="private source"))
                      for path, f in zip(paths, files)]
        rows[-1].update(functions=3, clauses=0)
        self.fake.lists["app_a"] = rows
        code, lines, err = self.json(folder, "--bin", "app")
        self.assertEqual(code, 0, err)
        scan = lines[-1]["implementation_scan"]
        self.assertIs(scan["complete"], False)
        dep = scan["crates"][0]
        self.assertEqual(dep["files"], files)
        self.assertEqual([f["path"] for f in dep["functions"]], paths)
        self.assertEqual([f["at"] for f in dep["functions"]],
                         [place, place, dict(place, file="./type/match.rs")])
        self.assertNotIn("private source", json.dumps(lines))

    def test_dependency_implementation_evidence_cannot_silently_disappear(self):
        folder = self.two_crates()
        for field, value in (("implementation", None), ("implementation", "future"), ("extern", 0),
                             ("test_only", 1), ("marks", [1]), ("clauses_complete", None),
                             ("from_macro", 1), ("body", False)):
            with self.subTest(field=field, value=value):
                rows = listed("one_of_each::getpid", crate="app_a")
                rows[1][field] = value
                self.fake.lists["app_a"] = rows
                code, lines, err = self.json(folder, "--bin", "app")
                self.assertNotEqual(code, 0, err)
                self.assertIsNone(lines[-1]["implementation_scan"])
                self.assertIn("app_a", lines[-1]["message"])
        rows = listed("one_of_each::getpid", crate="app_a")
        del rows[0]["target"]
        del rows[0]["tests"]
        del rows[0]["files"]
        rows[1]["at"] = None
        self.fake.lists["app_a"] = rows
        code, lines, err = self.json(folder, "--bin", "app")
        self.assertEqual(code, 0, err)
        first = lines[-1]["implementation_scan"]["crates"][0]
        self.assertIsNone(first["target"])
        self.assertIsNone(first["tests"])
        self.assertIsNone(first["files"])
        self.assertIsNone(first["functions"][0]["at"])
        self.assertEqual(first["functions"][0]["implementation"], "foreign")

    def test_malformed_dependency_locations_refuse_the_inventory(self):
        folder = self.two_crates()
        at = BY_PATH["one_of_each::getpid"]["at"]
        for index, key, value in ((0, "files", [{"path": "same.rs", "module": 1}]),
                                  (1, "at", dict(at, column=True)),
                                  (1, "at", dict(at, byte_end=at["byte_start"] - 1)),
                                  (1, "at", dict(at, end_line=at["line"] - 1))):
            with self.subTest(key=key, value=value):
                rows = listed("one_of_each::getpid", crate="app_a")
                rows[index][key] = value
                self.fake.lists["app_a"] = rows
                code, lines, err = self.json(folder, "--bin", "app")
                self.assertNotEqual(code, 0, err)
                self.assertIsNone(lines[-1]["implementation_scan"])
                self.assertIn("app_a", lines[-1]["message"])

    def test_inconsistent_contract_target_or_test_mode_withholds_both_scans(self):
        folder = self.two_crates()
        rows = listed("one_of_each::getpid", crate="app_a")
        self.fake.lists["app_a"] = rows
        for target, tests in (("aarch64-macos", False), ("x86_64-linux", True), ("x86_64-linux", 0)):
            rows[0].update(target=target, tests=tests)
            code, lines, err = self.json(folder, "--bin", "app")
            self.assertNotEqual(code, 0, err)
            self.assertIsNone(lines[-1]["implementation_scan"])
            self.assertIsNone(lines[-1]["read_scan"])
        for target in ("x86_64-linux", None):
            rows[0].update(target=target, tests=False)
            code, lines, err = self.json(folder, "--bin", "app", "--target", "aarch64-macos")
            self.assertNotEqual(code, 0, err)
            self.assertIn("target", lines[-1]["message"])
            self.assertIsNone(lines[-1]["implementation_scan"])

    def test_explicit_contract_target_rebuilds_dependency_interfaces_only_on_change(self):
        folder = self.two_crates()
        for target, rebuilt in (("x86_64-linux", 2), ("aarch64-macos", 2), ("aarch64-macos", 0),
                                ("x86_64-windows", 2), ("x86_64-linux", 2)):
            for name in ("app_a", "app_b", "app"):
                self.fake.lists[name] = listed(crate=name)
                self.fake.lists[name][0]["target"] = target
            self.fake.calls.clear()
            code, lines, err = self.json(folder, "--bin", "app", "--target", target)
            self.assertEqual(code, 0, err)
            self.assertEqual(len(self.fake.commands("interface")), rebuilt)
            self.assertEqual(len(self.fake.commands("contract-list")), 3)
            for command, _ in self.fake.calls:
                self.assertEqual(command[command.index("--target") + 1], target)
            self.assertTrue(all(c["target"] == target for c in lines[-1]["implementation_scan"]["crates"]))

    def test_dependency_header_lookups_keep_duplicates_and_omit_values(self):
        folder = self.two_crates()
        header, end = listed(crate="app_a")
        self.fake.lists["app_a"] = [header, end]
        event = {"name": "MODE", "optional": True, "present": False}
        for raw, expected in ((None, None), ([], []), ([dict(event, present=0)], None),
                              ([dict(event, value="hidden"), event], [event, event])):
            header["header_env_lookups"] = raw
            code, lines, err = self.json(folder, "--bin", "app")
            self.assertEqual(code, 0, err)
            scan = lines[-1]["read_scan"]
            self.assertIs(scan["complete"], False)
            self.assertEqual(scan["crates"][0]["header_env_lookups"], expected)
            self.assertNotIn("hidden", json.dumps(scan))
        del header["header_env_lookups"]
        self.assertIsNone(cargo_rattle._contract_reads(header)["header_env_lookups"])

    def test_missing_duplicate_or_wrong_crate_boundary_cannot_finish_the_package(self):
        folder = self.two_crates()
        header, end = listed(crate="app_a")
        for rows in ([], [header], [header, end, end], [header, header, end],
                     [header, dict(end, crate="app_b")], [dict(header, crate="app_b"), end]):
            self.fake.lists["app_a"] = rows
            code, lines, err = self.json(folder, "--bin", "app")
            self.assertNotEqual(code, 0, err)
            self.assertIsNone(lines[-1]["read_scan"])
            self.assertIn("app_a", lines[-1]["message"])

    def test_malformed_dependency_records_do_not_produce_a_scan(self):
        folder = self.two_crates()
        for row in (None, {}, {"version": True, "reason": "function"}, {"version": 1, "reason": "error"}):
            self.fake.lists["app_a"] = listed(crate="app_a")
            self.fake.lists["app_a"].insert(1, row)
            code, lines, err = self.json(folder, "--bin", "app")
            self.assertNotEqual(code, 0, err)
            self.assertIsNone(lines[-1]["read_scan"])

    def test_count_mismatches_in_unselected_dependencies_fail_before_merging(self):
        folder = self.two_crates()
        for field in ("types", "functions", "clauses"):
            for value in (False, 0.0, 1, -1, None):
                with self.subTest(field=field, value=value):
                    rows = listed(crate="app_a")
                    rows[-1][field] = value
                    self.fake.lists["app_a"] = rows
                    code, lines, err = self.json(folder, "--bin", "app")
                    self.assertNotEqual(code, 0, err)
                    self.assertEqual(len(lines), 1)
                    self.assertIn("app_a", lines[-1]["message"])
                    self.assertIsNone(lines[-1]["read_scan"])

    def test_lost_or_duplicate_records_and_malformed_clauses(self):
        folder = self.project()
        for change in ("lost", "duplicate", "missing path", "flag", "missing clauses", "inherited"):
            with self.subTest(change=change):
                rows = listed("one_of_each::midpoint")
                if change == "lost":
                    del rows[1]
                elif change == "duplicate":
                    rows.insert(1, rows[1])
                    rows[-1].update(functions=2, clauses=6)
                elif change == "missing path":
                    del rows[1]["path"]
                elif change == "missing clauses":
                    del rows[1]["clauses"]
                else:
                    rows[1]["clauses"][0]["inherited"] = 0 if change == "flag" else True
                self.fake.lists["hello"] = rows
                code, lines, err = self.json(folder)
                self.assertNotEqual(code, 0, err)
                self.assertIn("hello", lines[-1]["message"])
                self.assertIsNone(lines[-1]["read_scan"])

    def test_an_extension_record_does_not_contribute_clauses(self):
        folder = self.project()
        rows = listed("one_of_each::midpoint")
        rows.insert(1, {"version": 1, "reason": "extension", "clauses": [{"inherited": False}]})
        self.fake.lists["hello"] = rows
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(lines[-1]["clauses"], 3)

    def test_repeated_imported_type_is_valid_but_duplicate_trait_path_is_not(self):
        folder = self.two_crates()
        for name in ("app_a", "app_b"):
            rows = listed(crate=name)
            rows.insert(1, LINES[1])
            rows[-1].update(types=1)
            self.fake.lists[name] = rows
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(lines[-1]["types"], 2)
        for rows in self.fake.lists.values():
            rows.insert(1, trait_method("app_a::Scale::by"))
            rows[-1].update(functions=1)
        code, lines, err = self.json(folder, "--bin", "app")
        self.assertNotEqual(code, 0, err)
        self.assertIn("duplicate function path", lines[-1]["message"])

    def test_the_clauses_of_a_trait_in_another_crate_of_the_package(self):
        folder = self.two_crates()
        line = copy.deepcopy(BY_PATH["one_of_each::impl-Score-for-Range::add_to"])
        line.update(clauses=[], clauses_complete=False, contract_from="app_a::Scale::by")
        line["parameters"][1]["name"] = "own_name"
        self.fake.lists["app_a"] = listed(crate="app_a")
        self.fake.lists["app_a"].insert(1, trait_method("app_a::Scale::by", ("ensures", "result ≡ factor"),
                                                       parameters=("self", "factor")))
        self.fake.lists["app_a"][-1].update(functions=1, clauses=1)
        self.fake.lists["app"] = listed(crate="app")
        self.fake.lists["app"].insert(1, line)
        self.fake.lists["app"][-1].update(functions=1)
        code, lines, err = self.json(folder, "--bin", "app")
        self.assertEqual(code, 0, err)
        (made,) = [it for it in lines if it["reason"] == "function"]
        self.assertTrue(made["clauses_complete"])
        before = lines[-1]["implementation_scan"]["crates"][-1]["functions"][0]
        self.assertIs(before["clauses_complete"], False)
        self.assertEqual([(c["text"], c["inherited"], c["at"]["file"]) for c in made["clauses"]],
                         [("result ≡ factor", True, "src/there.rt")])
        self.assertEqual([p["name"] for p in made["parameters"]], ["self", "factor"])
        self.assertEqual(lines[-1]["clauses"], 0)  # it is written once, in app_a

    def test_the_clauses_of_a_trait_of_the_standard_library(self):
        folder = self.project()
        path = "one_of_each::impl-Iterator-for-Countdown::next"
        self.fake.lists["hello"] = listed(path)
        code, lines, _ = self.json(folder)
        self.assertEqual((code, lines[1]["clauses_complete"], lines[1]["contract_from"]), (0, False, NEXT))
        missing = lines[-1]["implementation_scan"]["library_export"]
        self.assertEqual(missing["status"], "missing")
        self.assertIsNone(missing["sha256"])
        self.assertEqual(missing["unresolved"], [NEXT])
        library = self.compiler / "std/contracts.jsonl"
        library.write_text(json.dumps(trait_method(NEXT, ("ensures", "next_gives self.old result self.new"),
                                                   parameters=("self",))) + "\n", encoding="utf-8")
        code, lines, _ = self.json(folder)
        self.assertEqual((code, lines[1]["clauses_complete"]), (0, True))
        scan = lines[-1]["implementation_scan"]
        export = scan["library_export"]
        self.assertEqual(export["status"], "unverified")
        self.assertEqual(export["sha256"], hashlib.sha256(library.read_bytes()).hexdigest())
        self.assertEqual((export["trait_methods"], export["used"], export["unresolved"]), (1, [NEXT], []))
        self.assertIn("core", export["interfaces"])
        self.assertIs(scan["complete"], False)
        self.assertFalse(scan["crates"][0]["functions"][0]["clauses_complete"])
        self.assertEqual([(c["text"], c["at"]) for c in lines[1]["clauses"]],
                         [("next_gives self.old result self.new", None)])

    def test_library_export_without_a_lookup(self):
        folder = self.project()
        self.fake.lists["hello"] = listed("one_of_each::midpoint")
        library = self.compiler / "std/contracts.jsonl"
        for data, status in [(None, "missing"), (b"", "unverified"), (b"\xff", "invalid-utf8")]:
            if data is not None:
                library.write_bytes(data)
            code, lines, err = self.json(folder)
            self.assertEqual(code, 0, err)
            export = lines[-1]["implementation_scan"]["library_export"]
            self.assertEqual((export["status"], export["used"], export["unresolved"]), (status, [], []))
            self.assertEqual(export["sha256"], None if data is None else hashlib.sha256(data).hexdigest())
        library.unlink()
        library.mkdir()
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(lines[-1]["implementation_scan"]["library_export"]["status"], "unreadable")

    def test_library_trait_ambiguity_is_not_resolved_by_row_order(self):
        folder = self.project()
        self.fake.lists["hello"] = listed("one_of_each::impl-Iterator-for-Countdown::next")
        library = self.compiler / "std/contracts.jsonl"
        first = trait_method(NEXT, ("ensures", "first"), parameters=("self",))
        second = trait_method(NEXT, ("ensures", "second"), parameters=("self",))
        for pair in ((first, second), (second, first), (first, first)):
            library.write_text("".join(json.dumps(r) + "\n" for r in pair), encoding="utf-8")
            code, lines, err = self.json(folder)
            self.assertEqual(code, 1, err)
            self.assertIn("duplicate library trait", lines[-1]["message"])
            self.assertIsNone(lines[-1]["implementation_scan"])

    def test_library_trait_resolution_uses_the_whole_path_and_arity(self):
        folder = self.project()
        self.fake.lists["hello"] = listed("one_of_each::impl-Iterator-for-Countdown::next")
        library = self.compiler / "std/contracts.jsonl"
        other = trait_method("other::Iterator::next", parameters=("self",))
        data = json.dumps(other).encode() + b"\r\n"
        library.write_bytes(data)
        code, lines, err = self.json(folder)
        self.assertEqual(code, 0, err)
        export = lines[-1]["implementation_scan"]["library_export"]
        self.assertEqual((export["trait_methods"], export["used"], export["unresolved"]), (1, [], [NEXT]))
        self.assertEqual(export["sha256"], hashlib.sha256(data).hexdigest())
        self.assertFalse(lines[1]["clauses_complete"])
        for wrong in (trait_method(NEXT), trait_method(NEXT, parameters=("self", "extra")),
                      dict(trait_method(NEXT, parameters=("self",)), clauses_complete=False)):
            library.write_text(json.dumps(wrong) + "\n", encoding="utf-8")
            code, lines, err = self.json(folder)
            self.assertEqual(code, 1, err)
            self.assertIn(NEXT, lines[-1]["message"])
            self.assertIsNone(lines[-1]["implementation_scan"])

    def test_the_settings_of_a_crate_say_what_is_left_unproved(self):
        folder = self.project(extra={"crates": {"hello": {"path": ".", "deps": ["std"], "unproved": ["io-error"]}}})
        _, lines, _ = self.json(folder)
        self.assertEqual(lines[0]["settings"], {"unproved": ["io-error"]})

    def test_a_line_ends_only_at_a_newline(self):
        folder = self.project()
        self.fake.lists["hello"] = listed("one_of_each::midpoint")
        self.fake.lists["hello"][1]["clauses"][0]["text"] = "a\u2028b\x85c\x0cd"
        code, lines, err = self.json(folder)
        self.assertEqual((code, lines[1]["clauses"][0]["text"]), (0, "a\u2028b\x85c\x0cd"), err)

    def test_a_refused_crate_gives_its_error_and_an_end(self):
        folder = self.project()
        self.fake.refusal = "error: nothing named `Missing` is in scope\n --> src/main.rt:3:5\n  |\n\nfound 1 error\n"
        code, lines, _ = self.json(folder)
        self.assertEqual(code, 101)
        self.assertIsNone(lines[-1]["implementation_scan"])
        self.assertEqual([line["reason"] for line in lines], ["error", "contracts-finished"])
        self.assertEqual((lines[0]["file"], lines[0]["line"], lines[-1]["errors"]), ("src/main.rt", 3, 1))
        code, out, err = self.contracts(folder)
        self.assertEqual((code, out), (101, ""))
        self.assertIn("Missing", err)

    def test_an_older_or_a_newer_compiler_is_named_as_the_reason(self):
        folder = self.project()
        self.fake.refusal = "usage: rattle STEP --crate-name NAME --output FILE [OPTION]... INPUT...\n"
        code, lines, _ = self.json(folder)
        self.assertEqual(code, 1)
        self.assertIn("use a newer compiler package", lines[-1]["message"])
        self.fake.refusal = ""
        self.fake.lists["hello"] = [dict(line, version=2) for line in listed()]
        code, lines, _ = self.json(folder)
        self.assertEqual(code, 1)
        self.assertIn("version 2", lines[-1]["message"])

    def test_the_text_for_a_person(self):
        folder = self.project()
        self.fake.lists["hello"] = listed("one_of_each::midpoint", "one_of_each::quotes", "one_of_each::at_most_ten",
                                          "one_of_each::impl-Score-for-Range::score", "one_of_each::getpid")
        code, out, err = self.contracts(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("hello (program)", out)
        self.assertIn("  one_of_each::midpoint  src/lib.rt:55\n      #[total]\n      pub fn midpoint(a: u8, b: u8) -> (u8, u8)\n"
                      "          requires { a ≤ b }\n          ensures lower { a ≤ result.0 }\n", out)
        self.assertIn("          ensures {\n              -- a comment with \"quotes\" and a \\ in it\n"
                      "              (result ≡ true) ⊎ (result ≡ false)\n          }\n", out)
        self.assertIn("(from a macro)", out)
        self.assertIn("ensures small { result ≤ $most }  ($most = 10)", out)
        self.assertIn("the clauses are those of `one_of_each::Score::score`", out)
        self.assertIn("its contract is an axiom", out)


if __name__ == "__main__":
    unittest.main()
