#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check all optimizer FlagM replacements, using the actual words printed by emit-flags.py."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more, mrs_nzcv, msr_nzcv, richer
from Arm64.Execute use Machine, execute, load
from Arm64.Richer use decode_richer, set_flags
from IntegerFlags.Fetch use advance, three
from IntegerFlags.Portable use flags, restored
from Prim.Native.Nat use ℕ, ◌%◌, ◌+◌, ◌/◌, ◌^◌
from native.Bool use eqb
from native.List use get_or
from std.Bool use false
from std.List use List, [], ◌∷◌
from std.Option use some, none
from std.Path use ap, refl, ◌≡◌

abbrev entry : Machine → List ℕ → Machine
entry s words = record s {
  registers = record s.registers { pc = 0 };
  bytes = λ p. get_or words (p / 4) 0 / 256 ^ (p % 4) % 256;
}

abbrev keep : Machine → Machine
keep s = execute (msr_nzcv 16) (execute (mrs_nzcv 16) s)
"""


def theorem(index, row):
    source, bit, flag, *words = row
    if words[-1] == 0:
        words.pop()
    sequence = ", ".join(f"0x{x:08X}" for x in words)
    advance = "three start" if len(words) == 3 else "advance (three start)"
    ref = f"execute (richer (set_flags {(bit-flag)%64} {1<<flag} {source})) s"
    # Keep all starting registers and flags symbolic. The code is read
    # little-endian from address zero and the stack is unconstrained.
    prop = f"""
pub flag_{index} : (s : Machine) →
    let start = entry s [ {sequence} ] in
    elim ({advance}) [
      none ↦ (some s ≡ none)
      | some t ↦ (flags t ≡ flags ({ref}))
        × (t.bytes ≡ start.bytes)
        × (t.registers.sp ≡ s.registers.sp)
        × (t.registers.q ≡ s.registers.q)
        × (t.registers.pc ≡ {len(words)*4})
        × ((r : ℕ) → eqb r 29 ≡ false → t.registers.x r ≡ s.registers.x r)
    ]
unfolding decode decode_more decode_richer load
flag_{index} s =
    let start = entry s [ {sequence} ] in
    let t : Machine = elim ({advance}) [ none ↦ s | some t ↦ t ] in
"""
    for field in "nzcv":
        other = ref if field == "vc"[flag] else "keep s"
        prop += (f"    let {field} : t.registers.{field} ≡ ({other}).registers.{field} = "
                 f"ap (λ n. eqb n 1) (omega) in\n")
    return prop + """    (grind_qf only (n, z, c, v, restored s), refl, refl, refl, refl, λ r h. grind_qf only h)
"""


def run(checker, path):
    rows = [list(map(int, line.split())) for line in path.read_text().splitlines()]
    expected = [(19, bit, 1) for bit in range(64)] + [(22, 0, 1), (21, 31, 0), (21, 63, 0)]
    if any(len(row) != 7 or any(not 0 <= x < 2**32 for x in row) for row in rows) or (
            [tuple(row[:3]) for row in rows] != expected):
        raise ValueError("missing or invalid optimizer flag case")
    with tempfile.TemporaryDirectory(dir=HERE.parent) as directory:
        root = Path(directory)
        shutil.copy(HERE / "antt-project.json", root)
        shutil.copytree(HERE / "src", root / "src")
        lib = root / "src/Lib.antt"
        lib.write_text("pub mod FlagCases\n" + lib.read_text())
        source = root / "src/FlagCases.antt"
        source.write_text(HEADER + "".join(theorem(i, row) for i, row in enumerate(rows)))
        result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=root,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=360)
        if (result.returncode or "0 not," not in result.stdout or
                "src/FlagCases.antt: 69 declaration(s) admitted, 0 rejected, 0 with holes" not in result.stdout):
            raise ValueError(result.stdout[:2000] + result.stdout[-650:])
        print(f"proved {len(rows)} flag sequences")
        # Flag 1 is carry from X19 bit 1. Use BFXIL from bit 2 instead.
        # Keep the same RMIF specification and require a failed proof.
        bad = rows[1].copy()
        bad[4] = 0xB3420A7D
        source.write_text(HEADER + theorem(1, bad))
        result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=root,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if result.returncode != 1 or not any(line.startswith("src/FlagCases.antt:") and
                "in `flag_1`" in line for line in result.stdout.splitlines()):
            raise ValueError(f"expected bit mutation to fail: {result.stdout[:1200]}")
        print("rejected incorrect bit extraction")
        source.write_text(HEADER + theorem(1, rows[1]))
        immediate = root / "src/Immediate.antt"
        original = immediate.read_text()
        # Change both the word and the decoded operand. Each encoding must
        # still decode correctly, leaving the semantic obligation to fail.
        for label, old, new, operand, replacement, obligation in (
            ("wrong constant", "128005F3", "128005D3", "movn 47", "movn 46", "long_effect"),
            ("live scratch", "8B1F0293", "8B1F0273", "D.add 19 20 31", "D.add 19 19 31", "rejoin"),
        ):
            immediate.write_text(original.replace(old, new).replace(operand, replacement))
            result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=root,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            if result.returncode != 1 or not any(line.startswith("src/Immediate.antt:") and
                    f"in `{obligation}`" in line for line in result.stdout.splitlines()):
                raise ValueError(f"expected {label} to fail: {result.stdout[-1500:]}")
            print(f"rejected {label}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("words", type=Path, nargs="?", default=HERE / "optimizer-flags.txt")
    args = parser.parse_args()
    run(args.checker.resolve(), args.words)
