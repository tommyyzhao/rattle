#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify dbm_witness.rt's checked_add_i64 overflow guard and DBM laws in AnTT."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from verified import LEAVES

MODULE = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, execute, load
from IntegerFlags.Fetch use advance
from Arm64.State use reg
from Arm64.Richer use decode_richer
from Prim.Native.Nat use ℕ, ◌+◌, ◌-◌, ◌%◌, ◌^◌, ◌≤◌, ◌<◌
from native.Bool use ltb
from native.Bits use bit_and_self
from std.Bool use Bool, cond, true, false, not, ◌&&◌
from std.Option use none, some
from std.Path use refl, ◌≡◌

abbrev W64 : ℕ
W64 = 2 ^ 64

abbrev H64 : ℕ
H64 = 2 ^ 63

abbrev wrap64 : ℕ → ℕ
wrap64 x = x % W64

-- Exact mirror of dbm_witness.rt's `checked_add_i64` sign-bit predicate:
-- `(a >= 0) == (b >= 0) && (s >= 0) != (a >= 0)`.
abbrev nonneg : ℕ → Bool
nonneg x = ltb x H64

-- Order-preserving bijection mapping two's-complement i64 words onto [0, 2^64 - 1]:
-- `bias w = signed(w) + 2^63`. Thus `pa - pb <= signed(c)` is `pa + H64 <= pb + bias c`
-- in pure Nat arithmetic, supporting negative edge weights directly.
abbrev bias : ℕ → ℕ
bias w = elim (nonneg w) [ true ↦ w + H64 | false ↦ w - H64 ]

abbrev same_bool : Bool → Bool → Bool
same_bool a b = elim a [ true ↦ b | false ↦ not b ]

abbrev overflows : ℕ → ℕ → Bool
overflows a b =
  let s = wrap64 (a + b) in
  same_bool (nonneg a) (nonneg b) && not (same_bool (nonneg s) (nonneg a))

-- 1. Two non-negative i64 values with guard = false never wrap and sum exactly.
pub checked_add_pos_safe : (a b : ℕ) →
    a < H64 → b < H64 → overflows a b ≡ false →
    (wrap64 (a + b) ≡ a + b) × (a + b < H64)
checked_add_pos_safe a b ha hb ok =
  let bound : a + b < H64 = grind_qf only (ha, hb, ok) in
  let exact : wrap64 (a + b) ≡ a + b = omega bound in
  (exact, bound)

-- 2. Two negative i64 values with guard = false represent the exact sum in [-2^63, -2].
pub checked_add_neg_safe : (a b : ℕ) →
    H64 ≤ a → a < W64 → H64 ≤ b → b < W64 → overflows a b ≡ false →
    (W64 + H64 ≤ a + b) × (wrap64 (a + b) + W64 ≡ a + b)
checked_add_neg_safe a b ha0 ha1 hb0 hb1 ok =
  let lo : W64 + H64 ≤ a + b = grind_qf only (ha0, ha1, hb0, hb1, ok) in
  let exact : wrap64 (a + b) + W64 ≡ a + b = omega lo in
  (lo, exact)

-- 3. Mixed-sign i64 additions can never trigger signed overflow.
pub checked_add_mixed_pos_neg : (a b : ℕ) →
    a < H64 → H64 ≤ b → b < W64 → overflows a b ≡ false
checked_add_mixed_pos_neg a b ha hb0 hb1 = grind_qf only (ha, hb0, hb1)

pub checked_add_mixed_neg_pos : (a b : ℕ) →
    H64 ≤ a → a < W64 → b < H64 → overflows a b ≡ false
checked_add_mixed_neg_pos a b ha0 ha1 hb = grind_qf only (ha0, ha1, hb)

-- 4. Completeness: true positive overflow and negative underflow always fire the guard.
pub pos_overflow_detected : (a b : ℕ) →
    a < H64 → b < H64 → H64 ≤ a + b → overflows a b ≡ true
pos_overflow_detected a b ha hb ov = grind_qf only (ha, hb, ov)

pub neg_overflow_detected : (a b : ℕ) →
    H64 ≤ a → a < W64 → H64 ≤ b → b < W64 → a + b < W64 + H64 → overflows a b ≡ true
neg_overflow_detected a b ha0 ha1 hb0 hb1 uv = grind_qf only (ha0, ha1, hb0, hb1, uv)

-- 5. Unified biased-Nat correctness: for any two i64 words passing the guard,
--    bias(wrap64(a + b)) + H64 == bias a + bias b (exact signed addition over Z).
pub checked_add_bias_exact : (a b : ℕ) →
    a < W64 → b < W64 → overflows a b ≡ false →
    bias (wrap64 (a + b)) + H64 ≡ bias a + bias b
checked_add_bias_exact a b ha hb ok = grind_qf only (ha, hb, ok)

-- 6. Signed difference-bound telescoping (including negative weights!),
--    reflexivity, and negative-cycle contradiction via the bias bijection.
pub signed_diff_telescope : (pa pb pd c1 c2 : ℕ) →
    c1 < W64 → c2 < W64 → overflows c1 c2 ≡ false →
    pa + H64 ≤ pb + bias c1 →
    pb + H64 ≤ pd + bias c2 →
    pa + H64 ≤ pd + bias (wrap64 (c1 + c2))
signed_diff_telescope pa pb pd c1 c2 hc1 hc2 ok h1 h2 =
  let exact : bias (wrap64 (c1 + c2)) + H64 ≡ bias c1 + bias c2 =
    checked_add_bias_exact c1 c2 hc1 hc2 ok in
  omega (h1, h2, exact)

pub signed_diff_reflexive : (p bound : ℕ) →
    bound < H64 → p + H64 ≤ p + bias bound
signed_diff_reflexive p bound hb = grind_qf only (hb)

pub signed_neg_cycle_unsat : (p c : ℕ) →
    H64 ≤ c → c < W64 → p + H64 ≤ p + bias c → ⊥
signed_neg_cycle_unsat p c hc0 hc1 h = grind_qf only (hc0, hc1, h)

-- 7. Machine-code bridge: `adds x2, x0, x1; cset x0, vs` (0xAB010002, 0x9A9F77E0)
--    sets x0 to 1 iff `overflows (reg s.registers 0) (reg s.registers 1)` is true.
pub adds_cset_vs_exact : (s : Machine) →
    elim (decode 0xAB010002) [
      none ↦ (some s ≡ none)
      | some i ↦
        let t = execute i s in
        elim (decode 0x9A9F77E0) [
          none ↦ (some t ≡ none)
          | some j ↦
            reg (execute j t).registers 0 ≡
              cond (overflows (reg s.registers 0) (reg s.registers 1)) 1 0
        ]
    ]
unfolding decode decode_more
adds_cset_vs_exact s = grind_qf
"""

DECLS = 18
LINKED_DECLS = DECLS + 11


SOURCE_SHA = "9e8880bfb7008068a62fdedf1b8b74f3c389d15833ffeb6af5c9d0818f130749"
SYMBOL = b"dbm_witness::checked_add_i64"

# Restricted lowering for the 211-crate kit. Vary only the operand fields, polarity
# and immediates exercised by the negative controls. All remaining bits
# must match before lifting the sign tests.
TEMPLATE = (
    0x8b0600e2, 0xea0700ff, 0xd2800000, 0x9a9f47e0,  # sum, x0 = nonneg(a)
    0xea0600df, 0xd2800001, 0x9a9f47e1,              # x1 = nonneg(b)
    0x12001c14, 0x6b21029f, 0x54000080,              # same signs -> index 13
    0xd2800020, 0xf840849e, 0xd65f03c0,              # Some(x2)
    0xea02005f, 0xd2800001, 0x9a9f47e1,              # x1 = nonneg(sum)
    0x12001c34, 0x6b20029f, 0x54ffff00,              # unchanged sign -> 10
    0xd2800002, 0xd2800000, 0xf840849e, 0xd65f03c0,  # None
)


def sign_lemma(words, start, src, dst):
    test, clear, select = words[start:start + 3]
    return f"""
pub emitted_sign_{src} : (s : Machine) →
    elim (decode {test:#x}) [
      none ↦ (some s ≡ none)
      | some i ↦
        let t = execute i s in
        elim (decode {clear:#x}) [
          none ↦ (some t ≡ none)
          | some j ↦
            let u = execute j t in
            elim (decode {select:#x}) [
              none ↦ (some u ≡ none)
              | some k ↦ reg (execute k u).registers {dst} ≡
                  cond (nonneg (reg s.registers {src})) 1 0
            ]
        ]
    ]
unfolding decode decode_more
emitted_sign_{src} s = grind_qf only (bit_and_self (reg s.registers {src}))
"""


def compare_lemma(words, start, left, right):
    return f"""
pub emitted_compare_{start} : (s : Machine) (a b : Bool) →
    reg s.registers {left} ≡ cond a 1 0 →
    reg s.registers {right} ≡ cond b 1 0 →
    load 4 s.registers.pc s.bytes ≡ {words[start]:#x} →
    load 4 (wrap64 (s.registers.pc + 4)) s.bytes ≡ {words[start + 1]:#x} →
    elim (advance (advance (some s))) [
      none ↦ (some s ≡ none)
      | some t ↦
        (t.registers.z ≡ same_bool a b)
        × (t.registers.pc ≡ wrap64 (s.registers.pc + 8))
        × (reg t.registers 2 ≡ reg s.registers 2)
        × (reg t.registers 0 ≡ reg s.registers 0)
        × (t.bytes ≡ s.bytes)
    ]
unfolding decode decode_more decode_richer
emitted_compare_{start} s a b x y first second =
  rw (first, second) (grind_qf only (x, y), omega, refl, refl, refl)
"""


def branch_lemma(words, index, target):
    # Target is a symbol word index from the control-flow specification,
    # independent of the encoded displacement. PC arithmetic wraps at 64 bits.
    delta = 4 * (target - index) % (1 << 64)
    return f"""
pub emitted_branch_{index} : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ {words[index]:#x} →
    elim (advance (some s)) [
      none ↦ (some s ≡ none)
      | some t ↦
        (t.registers.pc ≡ cond s.registers.z
          (wrap64 (s.registers.pc + {delta})) (wrap64 (s.registers.pc + 4)))
        × (reg t.registers 2 ≡ reg s.registers 2)
        × (t.registers.sp ≡ s.registers.sp)
        × (t.bytes ≡ s.bytes)
    ]
unfolding decode decode_more
emitted_branch_{index} s present = rw present (grind_qf, refl, refl, refl)
"""


def return_lemma(words, start, end, tag):
    pc = "s.registers.pc"
    state = "(some s)"
    premises = []
    args = []
    for index in range(start, end):
        args.append(f"w{index}")
        premises.append(f"    load 4 {pc} s.bytes ≡ {words[index]:#x} →")
        pc = f"(wrap64 ({pc} + 4))"
        state = f"(advance {state})"
    payload = "reg s.registers 2" if tag else "0"
    return f"""
pub emitted_return_{start} : (s : Machine) →
{chr(10).join(premises)}
    elim {state} [
      none ↦ (some s ≡ none)
      | some t ↦
        (reg t.registers 0 ≡ {tag})
        × (reg t.registers 2 ≡ {payload})
        × (t.registers.pc ≡ wrap64 (load 8 (reg s.registers 4) s.bytes))
        × (reg t.registers 4 ≡ wrap64 (reg s.registers 4 + 8))
        × (t.registers.sp ≡ s.registers.sp)
        × (t.bytes ≡ s.bytes)
    ]
unfolding decode decode_more decode_richer
emitted_return_{start} s {" ".join(args)} =
  rw ({", ".join(args)}) (refl, refl, refl, omega, refl, refl)
"""


def lifted_module(words):
    if len(words) != len(TEMPLATE):
        raise ValueError("unexpected checked_add_i64 extent")
    for i, (word, expected) in enumerate(zip(words, TEMPLATE)):
        mask = {0: (31 << 16) | (31 << 5), 8: 65536, 17: 65536, 9: 1, 18: 1, 10: 32, 19: 32}.get(i, 0)
        if (word ^ expected) & ~mask:
            raise ValueError(f"unsupported checked_add_i64 word {i}")

    def branch(index, comparison):
        return f"(not {comparison})" if words[index] & 1 else comparison

    first = branch(9, "(same_bool (nonneg a) (nonneg b))")
    second = branch(18, "(same_bool (nonneg total) (nonneg a))")
    signs = sign_lemma(words, 1, 7, 0) + sign_lemma(words, 4, 6, 1) + sign_lemma(words, 13, 2, 1)
    comparisons = compare_lemma(words, 7, 0, 1) + compare_lemma(words, 16, 1, 0)
    branches = branch_lemma(words, 9, 13) + branch_lemma(words, 18, 10)
    returns = return_lemma(words, 10, 13, 1) + return_lemma(words, 19, 23, 0)
    return MODULE + signs + comparisons + branches + returns + f"""
pub emitted_add : (s : Machine) →
    elim (decode {words[0]:#x}) [
      none ↦ (some s ≡ none)
      | some i ↦ reg (execute i s).registers 2 ≡
          wrap64 (reg s.registers 7 + reg s.registers 6)
    ]
unfolding decode decode_more
emitted_add s = grind_qf

pub lifted_tag : (a b : ℕ) →
    let total = wrap64 (a + b) in
    let tag : ℕ = cond {first} (cond {second} 1 0) 1 in
    tag ≡ cond (overflows a b) 0 1
lifted_tag a b = grind_qf
"""


ELF_CONTROLS = (
    (0, 16, "emitted_add"),
    (8, 16, "emitted_compare_7"), (17, 16, "emitted_compare_16"),
    (9, 0, "emitted_branch_9"), (18, 0, "emitted_branch_18"),
    (10, 5, "emitted_return_10"), (19, 5, "emitted_return_19"),
)


def check_elf(checker, elf, test):
    from native_elf import symbols
    pc, words = symbols(elf, {SYMBOL: None})[SYMBOL]
    module = lifted_module(words)
    LEAVES["check_module"](checker, module, LINKED_DECLS)
    if test:
        for index, bit, lemma in ELF_CONTROLS:
            changed = bytearray(elf)
            changed[pc + 4 * index + bit // 8] ^= 1 << (bit % 8)
            _, mutated = symbols(bytes(changed), {SYMBOL: None})[SYMBOL]
            LEAVES["expect_rejection"](checker, lifted_module(mutated), LINKED_DECLS, lemma)
        print("rejected ADD, comparison, branch and return mutations")
    print(f"checked emitted ADD, sign tests and lifted tag at {pc:#x}, ELF SHA256 {sha256(elf).hexdigest()}")
    return module


def proof_inputs(checker):
    """Bind every source in the mounted projects, including unused modules."""
    root = LEAVES["PROJECT"].resolve()
    projects = {"IntegerFlags": root}
    for name, path in json.loads((root / "antt-project.json").read_bytes())["mounts"].items():
        projects[name] = (root / path).resolve(strict=True)
    if set(projects) != {"IntegerFlags", "Arm64", "std", "native", "RattleIntegers", "RattleIeee"}:
        raise ValueError("unexpected AnTT projects")
    files = {}
    for name, folder in projects.items():
        manifest = folder / "antt-project.json"
        raw = manifest.read_bytes()
        config = json.loads(raw)
        extensions = [] if name == "std" else ["nat"]
        if config["name"] != name or config.get("native-extensions", []) != extensions:
            raise ValueError(f"unexpected project or native extensions in {manifest}")
        for dep, path in config.get("mounts", {}).items():
            if projects.get(dep) != (folder / path).resolve(strict=True):
                raise ValueError(f"unexpected mount for {dep} in {manifest}")
        files[name + "/antt-project.json"] = sha256(raw).hexdigest()
        src = folder / "src"
        if not (src / "Lib.antt").is_file():
            raise ValueError(f"missing AnTT library in {src}")
        for path in src.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"unexpected symlink in proof sources: {path}")
            if path.suffix == ".antt":
                files[name + "/" + path.relative_to(folder).as_posix()] = sha256(path.read_bytes()).hexdigest()
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    # A change to a negative control or its acceptance policy can leave
    # the positive module and the number of controls unchanged.
    drivers = {name: sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
               for name in ("verify-dbm-witness.py", "verified.py", "validate-leaves.py", "native_elf.py")}
    return {"verification_drivers": drivers, "checker_sha256": sha256(checker.read_bytes()).hexdigest(),
            "proof_inputs_sha256": sha256(encoded).hexdigest(), "proof_input_files": len(files)}


def receipt(source, module, inputs, elf):
    linked = elf is not None
    record = {
        "coverage": "dbm-laws+decoded-add-signs-comparisons-branches-returns+lifted-tag" if linked else "dbm-laws",
        "dbm_witness_rt_sha256": sha256(source).hexdigest(),
        "antt_module_sha256": sha256(module.encode()).hexdigest(),
        **inputs,
        "elf_sha256": sha256(elf).hexdigest() if linked else None,
        "declarations": LINKED_DECLS if linked else DECLS,
        "neg_controls_rejected": 4 + (len(ELF_CONTROLS) if linked else 0),
    }
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()


def controls(checker):
    cases = (
        ("dropped negation in overflow guard",
         "same_bool (nonneg a) (nonneg b) && not (same_bool (nonneg s) (nonneg a))",
         "same_bool (nonneg a) (nonneg b) && same_bool (nonneg s) (nonneg a)",
         "checked_add_pos_safe"),
        ("wrong half-range boundary",
         "H64 = 2 ^ 63",
         "H64 = 2 ^ 62",
         "checked_add_neg_safe"),
        ("unsound telescoping bound",
         "pa + H64 ≤ pd + bias (wrap64 (c1 + c2))",
         "pa + H64 ≤ pd + bias c1",
         "signed_diff_telescope"),
        # Keep the proof well-formed. A zero-weight self-loop now satisfies
        # all premises, so the contradiction must fail on mathematical grounds.
        ("zero-weight cycle",
         "H64 ≤ c → c < W64 → p + H64 ≤ p + bias c → ⊥",
         "0 ≤ c → c < W64 → p + H64 ≤ p + bias c → ⊥",
         "signed_neg_cycle_unsat"),
    )
    for label, old, new, expected in cases:
        if MODULE.count(old) != 1:
            raise ValueError(f"expected one mutation site for {label}")
        mutated = MODULE.replace(old, new, 1)
        LEAVES["expect_rejection"](checker, mutated, DECLS, expected)
    print(f"all {len(cases)} DBM witness negative controls rejected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", type=Path, default=Path("antt-linux"))
    parser.add_argument("--test", action="store_true", help="also run negative controls")
    parser.add_argument("--elf", type=Path, help="check linked dbm_witness::checked_add_i64")
    parser.add_argument("--replay", type=Path, help="rerun all checks and compare a saved receipt")
    args = parser.parse_args()
    checker = args.checker.resolve()
    test = args.test or args.replay is not None
    raw = Path(__file__).with_name("dbm_witness.rt").read_bytes()
    if sha256(raw).hexdigest() != SOURCE_SHA:
        raise ValueError("dbm_witness.rt changed; review source and proof before updating pin")
    elf = args.elf.read_bytes() if args.elf else None
    inputs = proof_inputs(checker)
    if elf is None:
        module = MODULE
        LEAVES["check_module"](checker, module, DECLS)
    else:
        module = check_elf(checker, elf, test)
    print(f"checked {DECLS if elf is None else LINKED_DECLS} DBM declarations, source SHA256 {SOURCE_SHA}", flush=True)
    if test:
        controls(checker)
        if proof_inputs(checker) != inputs:
            raise ValueError("AnTT inputs changed during verification")
        result = receipt(raw, module, inputs, elf)
        if args.replay and args.replay.read_bytes() != result:
            raise ValueError("receipt differs from fresh verification")
        print(result.decode(), end="")
