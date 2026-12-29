#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reject broken observations. Independently plant call bugs in disposable model copies."""
import itertools
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import functions  # noqa: E402


class TestInputs(unittest.TestCase):
    def cases(self, seed, size, count):
        rng = random.Random(seed)
        functions.programs(rng, size)
        rows = iter(functions.inputs(rng, size, count, seed))
        for i in range(size):
            self.assertEqual(next(rows), f"{i} {count}\n")
            yield [tuple(map(int, next(rows).split())) for _ in range(count)]
        self.assertIsNone(next(rows, None))

    def test_default_edge_flags(self):
        pairs = list(itertools.product(functions.EDGES, repeat=2))
        expected = set(itertools.product(functions.EDGES, functions.EDGES, range(16)))
        seen = set()
        for i, cases in enumerate(self.cases(1, 64, 128)):
            self.assertEqual([(x, y) for x, y, _ in cases[:len(pairs)]], pairs)
            self.assertEqual(sorted(f for _, _, f in cases), sorted(list(range(16)) * 8))
            seen.update(cases[:len(pairs)])
            if i % 16 == 15:
                self.assertEqual(seen, expected)
                seen.clear()

    def test_fixed_programs_across_seeds(self):
        # Holding the program and both operands fixed must still vary the flags.
        pairs = list(itertools.product(functions.EDGES, repeat=2))
        fixed = 11
        seen = [set() for _ in range(fixed)]
        for seed in range(1, 17):
            for i, cases in enumerate(self.cases(seed, fixed, len(pairs))):
                seen[i].update(cases)
        expected = set(itertools.product(functions.EDGES, functions.EDGES, range(16)))
        for cases in seen:
            self.assertEqual(cases, expected)


class TestFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # cta: x=3, y=7 gives 3*5 + 7 in the leaf, then +7 after the call.
        with tempfile.TemporaryDirectory() as tmp:
            app = functions.build(Path(tmp), ["cta"])
            cls.sample = subprocess.run([app], input="0 1\n3 7 9\n", text=True,
                                        capture_output=True, check=True).stdout
            cls.partial = subprocess.run([app], input="0", text=True, capture_output=True)

    def test_partial_header(self):
        self.assertEqual(self.partial.returncode, 2)

    def test_replayed_program(self):
        # The two programs take the same number of steps. Counts alone cannot distinguish them.
        data = "0 1\n3 7 9\n1 1\n3 7 9\n"
        with self.assertRaisesRegex(RuntimeError, "function 1"):
            functions.check_cases(data, self.sample * 2, ["cta", "csa"], 1)

    def test_replayed_input(self):
        header, row = self.sample.splitlines()
        replay = header.replace("cta 1 ", "cta 2 ") + "\n" + (row + "\n") * 2
        for changed in ("2 7 9", "3 6 9", "3 7 8"):
            with self.subTest(changed=changed), self.assertRaisesRegex(RuntimeError, "case 1"):
                functions.check_cases(f"0 2\n3 7 9\n{changed}\n", replay, ["cta"], 2)

    def test_incomplete_or_extra_trace(self):
        data = "0 1\n3 7 9\n"
        functions.check_cases(data, self.sample, ["cta"], 1)
        header = self.sample.splitlines()[0]
        for trace in ("", header + "\n", self.sample * 2, self.sample.replace("cta 1 ", "cta 2 ")):
            with self.subTest(trace=trace), self.assertRaises(RuntimeError):
                functions.check_cases(data, trace, ["cta"], 1)

    def check_rejected(self, data, message):
        r = subprocess.run([functions.ORACLE], input=data, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(message, r.stderr)

    def test_example(self):
        self.assertEqual(self.sample.splitlines()[1].split()[6], "29")
        r = subprocess.run([functions.ORACLE], input=self.sample, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "1 functions, 1 cases, 9 model steps: all agree")

    def test_no_vacuous_success(self):
        self.check_rejected("", "no observations")
        self.check_rejected(self.sample.splitlines()[0] + "\n", "expected a decimal number")
        self.check_rejected(self.sample.replace("cta ", "q "), "unknown program")

    def test_wrong_image(self):
        # Even if two operations produce the same number at (0, 0),
        # the linked instruction has to match the source.
        header, _ = self.sample.splitlines()
        data = header.replace("cta ", "csa ") + "\n" + " ".join(["0"] * 22) + "\n"
        self.check_rejected(data, "linked words differ")

    def test_observations(self):
        header, data = self.sample.splitlines()
        for i, field in enumerate(["x0", "x1", "sp", "fp", "lr", "nzcv"], start=6):
            with self.subTest(field=field):
                row = data.split()
                row[i] = str(int(row[i]) ^ 1)
                self.check_rejected(header + "\n" + " ".join(row) + "\n", field + ": spec=")

    def test_preserved_registers(self):
        header, data = self.sample.splitlines()
        fields = data.split()
        self.assertEqual(list(map(int, fields[12:])), [(r << 48) + r for r in range(19, 29)])
        for r in range(19, 29):
            with self.subTest(register=r):
                row = fields.copy()
                row[12 + r - 19] = str(r)  # Only the low half survived.
                self.check_rejected(header + "\n" + " ".join(row) + "\n", f"x{r}: spec=")
        for row in (fields[:12], fields[:12] + fields[14:], fields[:-1], fields + ["0"]):
            self.check_rejected(header + "\n" + " ".join(row) + "\n", "invalid observation")

    def test_runner_rejects_unrecognized_templates_before_observation(self):
        # Harmless substitutions outside the allowed integer and call templates.
        for op, asm in (("a", "nop"), ("c", functions.ASM["c"].replace("add x0, x0, x1", "nop"))):
            with self.subTest(op=op), tempfile.TemporaryDirectory() as tmp, mock.patch.dict(functions.ASM, {op: asm}):
                app = functions.build(Path(tmp), [op])
                r = subprocess.run([app], input="0 1\n3 7 9\n", text=True, capture_output=True)
                self.assertEqual(r.returncode, 2)
                self.assertIn("unsupported observer instruction sequence", r.stderr)
                self.assertEqual(r.stdout, "")

    def test_swapped_registers(self):
        header, data = self.sample.splitlines()
        for a, b in itertools.combinations(range(19, 29), 2):
            with self.subTest(a=a, b=b):
                row = data.split()
                i, j = 12 + a - 19, 12 + b - 19
                row[i], row[j] = row[j], row[i]
                self.check_rejected(header + "\n" + " ".join(row) + "\n", f"x{a}: spec=")


# A successful build is required. A type error or missing tool cannot count
# as a detected fault. Only the Lean model changes, never the native code.
BUGS = [
    ("BL skips the instruction at the return site",
     "30 (s.pc + 4)", "30 (s.pc + 8)", "step failed"),
    ("LDP loses the post-index writeback",
     "if idx.val == 2 then s' else writeRegSP s' rn (base + pairOffset imm)\n  | .str",
     "s'\n  | .str", "sp: spec="),
    ("STP saves the wrong register for FP",
     "addr (readReg s rt)) (addr + 8)", "addr (readReg s rt2)) (addr + 8)", "fp: spec="),
    ("ADD ignores the shift",
     "rd (readReg s rn + (readReg s rm <<< amt))",
     "rd (readReg s rn + (readReg s rm <<< (amt % 1)))", "x0: spec="),
]


def plant():
    for title, before, after, expected in BUGS:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "arm64-model"
            shutil.copytree(HERE.parent, copy, ignore=shutil.ignore_patterns(".lake", "__pycache__"))
            source = copy / "A64/Exec.lean"
            text = source.read_text(encoding="utf-8")
            if text.count(before) != 1:
                sys.exit(f"cannot plant {title}: expected exactly one match")
            source.write_text(text.replace(before, after), encoding="utf-8")
            subprocess.run(["lake", "build", "a64-functions"], cwd=copy, check=True)
            r = subprocess.run([sys.executable, "-I", HERE / "functions.py", "--count", "8",
                                "--functions", "11", "--oracle", copy / ".lake/build/bin/a64-functions"],
                               capture_output=True, text=True)
            if r.returncode != 1 or "DIFFERENCE " not in r.stderr or expected not in r.stderr:
                sys.exit(f"MISSED {title}\n{r.stdout}{r.stderr}")
            print(f"FOUND {title}\n  {r.stderr.strip()}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--plant"]:
        plant()
    else:
        unittest.main()
