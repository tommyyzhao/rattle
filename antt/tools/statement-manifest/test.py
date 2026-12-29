#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run with a built antt-core executable as the only argument."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from export import CHUNK, SHOW_HEADER, batch_statements, encode, read_origins


HERE = Path(__file__).resolve().parent
SOURCE = (HERE / "example.core.antt").read_text(encoding="utf-8")


def read_batch(data, names, package="demo", schema="rattle.core-statements.v1"):
    output = io.BytesIO()
    actual = batch_statements(io.BytesIO(data), names, output, package, schema)
    rows = json.loads(output.getvalue())
    identity = {"schema": schema, "package": package,
                "statements": [[row["name"], row["sha256"]] for row in rows]}
    if actual != hashlib.sha256(encode(identity)).hexdigest():
        raise AssertionError("review identity differs from exported rows")
    return rows


class StatementManifest(unittest.TestCase):
    def export(self, source=SOURCE, names=("claim", "all"), package="demo", expect=None, refused=False,
               require_all=False, inventory=None, origins=None):
        with tempfile.TemporaryDirectory() as temp:
            paths = []
            for i, text in enumerate([source] if isinstance(source, str) else source):
                path = Path(temp) / f"test{i}.core.antt"
                path.write_bytes(text.encode())
                paths.append(path)
            command = [sys.executable, HERE / "export.py", "--checker", CHECKER, "--package", package]
            if require_all:
                command.append("--require-all-definitions")
            if origins is not None:
                review = Path(temp) / "reviewed origins"
                review.write_bytes(encode(["rattle.reviewed-origins.v1", package, origins]))
                command.extend(["--reviewed-origins", review])
            if inventory is not None:
                review = Path(temp) / "reviewed names"
                review.write_bytes(inventory)
                command.extend(["--show-file", review])
            for name in names:
                command.extend(["--show", name])
            if expect is not None:
                command.extend(["--expect", expect])
            result = subprocess.run(command + paths, capture_output=True, timeout=60)
        if refused:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_order_and_identity(self):
        raw = self.export()
        doc = json.loads(raw)
        self.assertEqual(raw, encode(doc) + b"\n")
        self.assertEqual(doc["schema"], "rattle.core-statements.v1")
        self.assertEqual([row["name"] for row in doc["statements"]], ["all", "claim"])
        self.assertEqual(raw, self.export(names=("all", "claim"), expect=doc["set_sha256"]))
        for item in doc["statements"]:
            self.assertEqual(hashlib.sha256(item["evidence"].encode()).hexdigest(), item["sha256"])
        for options in [dict(names=("claim",)), dict(names=("all", "claim", "mid")), dict(package="second")]:
            error = self.export(**options, expect=doc["set_sha256"], refused=True)
            self.assertIn(b"differs from the reviewed set", error)

    def test_transitive_change_and_unrelated_body(self):
        doc = json.loads(self.export())
        changed = SOURCE.replace("low = t", "low = f")
        other = json.loads(self.export(changed))
        self.assertEqual(doc["statements"][0], other["statements"][0])
        self.assertNotEqual(doc["statements"][1]["sha256"], other["statements"][1]["sha256"])
        # Check the risk explicitly. The individual claim term did not change.
        def claim_line(manifest):
            lines = manifest["statements"][1]["evidence"].splitlines()
            return next(line for line in lines if line.startswith("-- content hash of the statement of claim:"))
        self.assertEqual(claim_line(doc), claim_line(other))
        self.export(changed, expect=doc["set_sha256"], refused=True)
        unused = self.export(SOURCE.replace("unused = f", "unused = t"), expect=doc["set_sha256"])
        self.assertNotEqual(doc["inputs"], json.loads(unused)["inputs"])

    def test_green_strengthening_and_weakening(self):
        stronger = SOURCE.replace("claim : Is mid\nclaim = yes mid", "claim : (b : B) → Is b\nclaim = λ b. yes b")
        weak = json.loads(self.export())["set_sha256"]
        strong = json.loads(self.export(stronger))["set_sha256"]
        self.assertNotEqual(weak, strong)
        self.export(stronger, expect=weak, refused=True)
        self.export(expect=strong, refused=True)

    def test_same_binders_different_conclusion_requires_review(self):
        # The quantifier count, names and types stay the same. Either
        # conclusion is provable, but they refer to different arguments.
        base = SOURCE.split("claim :", 1)[0]
        def statement(result, witness):
            return (base + f"claim : (x : B) → (y : B) → Is {result}\n"
                    f"claim = λ x. λ y. yes {witness}\n")
        first = statement("x", "x")
        second = statement("y", "y")
        left = json.loads(self.export(first, names=("claim",)))
        right = json.loads(self.export(second, names=("claim",)))
        self.assertNotEqual(left["set_sha256"], right["set_sha256"])
        for text, reviewed in [(first, right), (second, left)]:
            error = self.export(text, names=("claim",), expect=reviewed["set_sha256"], refused=True)
            self.assertIn(b"differs from the reviewed set", error)
        # The right statement with the wrong witness must fail checking
        # even if its statement digest was already reviewed.
        error = self.export(statement("y", "x"), names=("claim",), expect=right["set_sha256"], refused=True)
        self.assertIn(b"antt-core did not complete the export", error)

    def test_new_proof_of_same_statement_changes_only_input_identity(self):
        reviewed = json.loads(self.export())
        alternate = SOURCE.replace("claim = yes mid", "claim = yes low")
        candidate = json.loads(self.export(alternate, expect=reviewed["set_sha256"]))
        self.assertEqual(candidate["statements"], reviewed["statements"])
        self.assertNotEqual(candidate["inputs"], reviewed["inputs"])

    def test_cross_file_dependencies_with_repeated_short_names(self):
        base, _ = SOURCE.split("claim :", 1)
        claims = '''"left.claim" : Is mid
"left.claim" = yes mid

"right.claim" : Is f
"right.claim" = yes f
'''
        names = ("left.claim", "right.claim")
        old = json.loads(self.export([base, claims], names))
        new = json.loads(self.export([base.replace("low = t", "low = f"), claims], names))
        self.assertEqual([row["name"] for row in old["statements"]], list(names))
        self.assertNotEqual(old["statements"][0]["sha256"], new["statements"][0]["sha256"])
        self.assertEqual(old["statements"][1], new["statements"][1])
        self.export([claims, base], names, refused=True)
        inventory = (*names, "low", "mid", "unused")
        reviewed = json.loads(self.export([base, claims], inventory, require_all=True))
        self.export([base.replace("low = t", "low = f"), claims], inventory, require_all=True,
                    expect=reviewed["set_sha256"], refused=True)

    def test_origin_inventory_validation(self):
        left = ["left", "f", "plain"]
        row = ["claim", left]
        rows = [row, ["second", ["left", "f", "io"]], ["other", ["right", "f", "plain"]], ["h", None]]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "origins"
            def data(items):
                return encode(["rattle.reviewed-origins.v1", "demo", items])
            path.write_bytes(data(rows))
            self.assertEqual(read_origins(path, "demo"), (dict(rows), hashlib.sha256(data(rows)).hexdigest()))
            with self.assertRaises(ValueError):
                read_origins(path, "other")
            for bad in (b"{}", b"\xff", data(rows).replace(b".v1", b".v2"), data([]),
                        data([row, ["other", left]]), data([row, ["claim", None]]),
                        data([["claim", ["left", "f"]]]), data([["claim", ["left", "f", 1]]]),
                        data([["claim", ["left", " ", "io"]]]), data([["a\0b", None]])):
                path.write_bytes(bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    read_origins(path, "demo")

    def test_reviewed_origins_bind_names_obligations_and_evidence(self):
        left, right = ["left", "f", "ensures"], ["right", "f", "ensures"]
        helpers = [["low", None], ["mid", None], ["unused", None]]
        rows = [["claim", left], ["all", right], *helpers]
        raw = self.export(names=(), origins=rows, require_all=True)
        doc = json.loads(raw)
        self.assertEqual(raw, encode(doc) + b"\n")
        self.assertEqual(doc["schema"], "rattle.reviewed-origins.v1")
        pairs = [[r["name"], r["origin"], r["sha256"]] for r in doc["statements"]]
        self.assertEqual([r[:2] for r in pairs], sorted(rows))
        identity = {"schema": doc["schema"], "package": "demo", "statements": pairs}
        expected = hashlib.sha256(encode(identity)).hexdigest()
        self.assertEqual(doc["set_sha256"], expected)
        self.assertEqual(self.export(names=(), origins=rows[::-1], require_all=True, expect=expected), raw)
        self.export(names=(), origins=rows, refused=True)
        self.export(names=(), origins=rows[:-1], require_all=True, refused=True)
        self.export(names=tuple(dict(rows)), require_all=True, expect=expected, refused=True)
        for changed in ([["claim", right], ["all", left], *helpers],
                        [["claim", None], *rows[1:]]):
            self.export(names=(), origins=changed, require_all=True, expect=expected, refused=True)
        self.export(SOURCE.replace("low = t", "low = f"), names=(), origins=rows,
                    require_all=True, expect=expected, refused=True)
        # The smaller file and inventory agree with one another, but omit an approved definition.
        shorter = SOURCE.split("all :", 1)[0]
        remaining = [rows[0], *helpers]
        self.export(shorter, names=(), origins=remaining, require_all=True)
        self.export(shorter, names=(), origins=remaining, require_all=True, expect=expected, refused=True)

    def test_reviewed_inventory_covers_exactly_the_input_definitions(self):
        names = ("claim", "mid", "unused", "all", "low")
        split = SOURCE.index("claim :")
        parts = [SOURCE[:split], SOURCE[split:]]
        raw = self.export(parts, names, require_all=True)
        strict = json.loads(raw)
        self.assertEqual(strict["schema"], "rattle.core-definitions.v1")
        expected = strict["set_sha256"]
        identity = {"schema": strict["schema"], "package": "demo",
                    "statements": [[row["name"], row["sha256"]] for row in strict["statements"]]}
        self.assertEqual(expected, hashlib.sha256(encode(identity)).hexdigest())
        self.assertEqual(self.export(parts, names[::-1], require_all=True, expect=expected), raw)
        selected = json.loads(self.export(parts, names))
        self.assertEqual(strict["statements"], selected["statements"])
        self.assertNotEqual(expected, selected["set_sha256"])
        self.export(parts, names, expect=expected, refused=True)
        self.export(parts, names, require_all=True, expect=selected["set_sha256"], refused=True)
        # A change outside the selection keeps the item count and selected evidence.
        renamed = SOURCE.replace("unused", "other")
        self.export(renamed, expect=json.loads(self.export())["set_sha256"])
        for source, requested in [
            (renamed, names), (SOURCE, ("claim", "all")),
            (SOURCE + "\nextra : B\nextra = f\n", names),
            (SOURCE.replace("unused : B\nunused = f\n", ""), names),
            (SOURCE, (*names, "Prim.Fiber")), (SOURCE, (*names, "B")),
        ]:
            with self.subTest(names=requested, length=len(source)):
                self.export(source, requested, require_all=True, refused=True)

    def test_inventory_checked_in_both_output_modes(self):
        base = [CHECKER, "--kernel", "both", "--require-all-definitions"]
        for flags in ([], ["--batch-hashes"]):
            for args, code in [([], 2), (["--show", "claim"] * 2, 2), (["--show", "claim"], 1)]:
                result = subprocess.run([*base, *flags, *args, HERE / "example.core.antt"],
                                        capture_output=True, timeout=60)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertFalse(result.stdout.endswith(b"passed\n"))
                if code == 1:
                    self.assertIn(b"input definition missing from --show", result.stderr)

    def test_inventory_file_has_the_same_review_identity(self):
        source = SOURCE + '\n"θέμα" : Is mid\n"θέμα" = yes mid\n'
        for strict in (False, True):
            names = ["θέμα", "claim", "all"]
            if strict:
                names.extend(["unused", "mid", "low"])
            raw = self.export(source, names, require_all=strict)
            data = SHOW_HEADER + str(len(names)).encode() + b"\n" + b"".join(n.encode() + b"\0" for n in names)
            self.assertEqual(self.export(source, (), require_all=strict, inventory=data,
                                         expect=json.loads(raw)["set_sha256"]), raw)
            with tempfile.TemporaryDirectory() as folder:
                review = Path(folder) / "names"
                review.write_bytes(data)
                path = Path(folder) / "test.core.antt"
                path.write_bytes(source.encode())
                command = [CHECKER, "--kernel", "both", "--batch-hashes", "--show-file", review, path]
                batch = subprocess.check_output(command, timeout=60)
                self.assertEqual([row["name"] for row in read_batch(batch, names)], names)
        self.export(names=(), inventory=SHOW_HEADER + b"1\nclaim\0", require_all=True, refused=True)
        self.export(names=("claim",), inventory=SHOW_HEADER + b"1\nall\0", refused=True)

    def test_malformed_inventories_fail_before_output(self):
        with tempfile.TemporaryDirectory() as folder:
            review = Path(folder) / "names"
            command = [CHECKER, "--show-file", review, HERE / "example.core.antt"]
            for body in (b"0\n", b"01\nall\0", b"+1\nall\0", b"1\nall", b"2\nall\0", b"1\nall\0claim\0",
                         b"2\nall\0all\0", b"2\nall\0\0", b"2\nall\0 \t\0", b"2\nall\0\xff\0",
                         b"1\nall\0\n", b"1000001\nall\0", b"1\n" + b"x" * (1 + (1 << 20)) + b"\0"):
                with self.subTest(prefix=body[:20]):
                    review.write_bytes(SHOW_HEADER + body)
                    result = subprocess.run(command, capture_output=True, timeout=20)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, b"")
                    self.export(names=(), inventory=review.read_bytes(), refused=True)

    def test_no_partial_manifest(self):
        self.export(names=("claim", "missing"), refused=True)
        self.export(names=("claim", "claim"), refused=True)
        self.export(SOURCE.replace("claim = yes mid", "claim = t"), refused=True)
        self.export(SOURCE.replace("low : B\nlow = t", "axiom low : B"), refused=True)

    def test_batch_matches_standalone_hashes(self):
        names = ["claim", "all", "Prim.Equiv", "θέμα"]
        source = SOURCE + '\n"θέμα" : Is mid\n"θέμα" = yes mid\n'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.core.antt"
            path.write_bytes(source.encode())
            core = [CHECKER, "--kernel", "both"]
            args = [arg for name in names for arg in ("--show", name)]
            raw = subprocess.check_output([*core, "--batch-hashes", *args, path], timeout=60)
            for item in read_batch(raw, names):
                separate = subprocess.check_output(
                    [*core, "--hashes", "--show", item["name"], path], timeout=60)
                self.assertEqual(item["evidence"].encode(), separate)
            for extra in (["--hashes"], ["--show", "all"], ["--show", "absent"],
                          ["--allow-axioms", "low"], ["--step-limit", "1"]):
                result = subprocess.run([*core, "--batch-hashes", *args, *extra, path],
                                        capture_output=True, timeout=60)
                self.assertNotEqual(result.returncode, 0, extra)
                self.assertFalse(result.stdout.endswith(b"\npassed\n"))

    def test_incomplete_or_mislabelled_batch_is_refused(self):
        names = ["all", "claim"]
        raw = subprocess.check_output([CHECKER, "--kernel", "both", "--batch-hashes",
                                       "--show", "all", "--show", "claim", HERE / "example.core.antt"], timeout=60)
        self.assertEqual(len(read_batch(raw, names)), 2)
        for end in range(len(raw)):
            with self.assertRaises(ValueError):
                read_batch(raw[:end], names)
        for data in (raw + b"passed\n", raw.replace(b"claim\n", b"other\n", 1),
                     raw.replace(b"evidence ", b"evidence 999999999999999999999", 1),
                     raw.replace(b"name 3\n", b"name 4\n", 1), raw.replace(b".v1\n", b".v2\n", 1)):
            with self.assertRaises(ValueError):
                read_batch(data, names)
        with self.assertRaises(ValueError):
            read_batch(raw, names[::-1])

    def test_streaming_identity_matches_whole_object(self):
        def frame(tag, value):
            data = value.encode()
            return tag + b" " + str(len(data)).encode() + b"\n" + data + b"\n"

        names = sorted(['a"\n\\', "e\u0301", "é", "λ" * (CHUNK + 1)])
        batch = b"antt-core.batch-hashes.v1\n"
        batch += b"".join(frame(tag, "x") for tag in (b"kernel", b"kernel", b"checked", b"native"))
        batch += b"".join(frame(b"name", name) + frame(b"evidence", str(i))
                          for i, name in enumerate(names))
        for schema in ("rattle.core-statements.v1", "rattle.core-definitions.v1"):
            with self.subTest(schema=schema):
                rows = read_batch(batch + b"passed\n", names, 'δ"\\\t', schema)
                self.assertEqual([row["name"] for row in rows], names)
                for suffix in (b"", b"passed", b"passed\n!"):
                    with self.assertRaises(ValueError):
                        read_batch(batch + suffix, names, "demo", schema)

    def test_streaming_canonical_bytes_and_late_failures(self):
        def frame(tag, data):
            return tag + b" " + str(len(data)).encode() + b"\n" + data + b"\n"

        name = 'a"\nθέμα'
        # Split a four-byte character, escape control bytes, and spill the common prefix.
        body = b"x" * (CHUNK - 1) + '🌐∀\x00\t\n"\\'.encode()
        common = [(b"kernel", body), (b"kernel", b"k"), (b"checked", b"c"), (b"native", b"n")]
        prefix = b"antt-core.batch-hashes.v1\n" + b"".join(frame(*pair) for pair in common)
        prefix += frame(b"name", name.encode())
        batch = prefix + frame(b"evidence", body) + b"passed\n"
        evidence = b"".join(value + b"\n" for _, value in common) + body + b"\npassed\n"
        sha = hashlib.sha256(evidence).hexdigest()
        identity = {"schema": "rattle.core-statements.v1", "package": "demo", "statements": [[name, sha]]}
        with tempfile.TemporaryDirectory() as folder:
            checker = Path(folder) / "checker"
            checker.write_text("""#!/bin/sh
mode=$3
if test -f "$(dirname "$0")/inventory"; then
    shift 2
    if test "$1" = --batch-hashes; then shift; fi
    if test "$1" = --require-all-definitions; then shift; fi
    test "$1" = --show-file && test "$2" = names && test -f names || exit 2
fi
cd "$(dirname "$0")" || exit 1
if test -f change; then printf x >> inventory; fi
case "$mode" in
    --batch-hashes) cat batch || exit 1; exit "$(cat status)";;
    *) cat listing || exit 1; exit "$(cat listing_status)";;
esac
""")
            checker.chmod(0o700)
            source = HERE / "example.core.antt"
            command = [sys.executable, HERE / "export.py", "--checker", checker, "--package", "demo",
                       "--show", name, source]
            expected = dict(identity, inputs=[{"file": source.name, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}],
                            checker_sha256=hashlib.sha256(checker.read_bytes()).hexdigest(), kernel_request="both",
                            set_sha256=hashlib.sha256(encode(identity)).hexdigest(), listing=body.decode(),
                            statements=[{"name": name, "sha256": sha, "evidence": evidence.decode()}])
            for listing, data, status in [(body, batch, 0), (body, batch, 1), (body, batch, -1), (body, batch + b"!", 0),
                                          (b" \t\n", batch, 0), (body + b"\xf0", batch, 0),
                                          (body, prefix + frame(b"evidence", body + b"\xf0") + b"passed\n", 0)]:
                (Path(folder) / "listing").write_bytes(listing)
                (Path(folder) / "batch").write_bytes(data)
                (Path(folder) / "status").write_text(str(int(status > 0)))
                (Path(folder) / "listing_status").write_text(str(int(status < 0)))
                result = subprocess.run(command, capture_output=True, timeout=20)
                if listing == body and data == batch and status == 0:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, encode(expected) + b"\n")
                    inventory = Path(folder) / "inventory"
                    inventory.write_bytes(SHOW_HEADER + b"1\n" + name.encode() + b"\0")
                    from_file = command[:-3] + ["--show-file", inventory, source]
                    self.assertEqual(subprocess.check_output(from_file, timeout=20), result.stdout)
                    (Path(folder) / "change").touch()
                    changed = subprocess.run(from_file, capture_output=True, timeout=20)
                    self.assertNotEqual(changed.returncode, 0)
                    self.assertIn(b"--show-file changed", changed.stderr)
                    self.assertEqual(changed.stdout, b"")
                    inventory.write_bytes(encode(["rattle.reviewed-origins.v1", "demo", [[name, ["m", "f", "io"]]]]))
                    origin_command = command[:-3] + ["--require-all-definitions", "--reviewed-origins", inventory, source]
                    changed = subprocess.run(origin_command, capture_output=True, timeout=20)
                    self.assertNotEqual(changed.returncode, 0)
                    self.assertIn(b"--reviewed-origins changed", changed.stderr)
                    self.assertEqual(changed.stdout, b"")
                    (Path(folder) / "change").unlink()
                    inventory.unlink()
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    CHECKER = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
