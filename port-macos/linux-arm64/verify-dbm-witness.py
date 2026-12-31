#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify dbm_witness.rt's checked_add_i64 overflow guard and DBM laws in AnTT."""
import argparse
from hashlib import sha256
from pathlib import Path

from verified import LEAVES

MODULE = """-- SPDX-License-Identifier: Apache-2.0
from Prim.Native.Nat use ℕ, ◌+◌, ◌-◌, ◌%◌, ◌^◌, ◌≤◌, ◌<◌
from native.Bool use ltb
from std.Bool use Bool, true, false, not, ◌&&◌
from std.Path use ◌≡◌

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
"""

DECLS = 17


def controls(checker):
    cases = (
        ("dropped negation in overflow guard",
         "same_bool (nonneg a) (nonneg b) && not (same_bool (nonneg s) (nonneg a))",
         "same_bool (nonneg a) (nonneg b) && same_bool (nonneg s) (nonneg a)",
         "in `checked_add_pos_safe`"),
        ("wrong half-range boundary",
         "H64 = 2 ^ 63",
         "H64 = 2 ^ 62",
         "in `checked_add_neg_safe`"),
        ("unsound telescoping bound",
         "pa + H64 ≤ pd + bias (wrap64 (c1 + c2))",
         "pa + H64 ≤ pd + bias c1",
         "in `signed_diff_telescope`"),
        ("unsound non-strict cycle",
         "H64 ≤ c → c < W64 → p + H64 ≤ p + bias c → ⊥",
         "c < W64 → p + H64 ≤ p + bias c → ⊥",
         "in `signed_neg_cycle_unsat`"),
    )
    for label, old, new, expected in cases:
        assert MODULE.count(old) == 1, label
        mutated = MODULE.replace(old, new, 1)
        try:
            LEAVES["check_module"](checker, mutated, DECLS)
        except ValueError as error:
            if expected not in str(error):
                raise ValueError(f"{label}: unexpected error {error}") from error
        else:
            raise ValueError(f"accepted unsound DBM witness module: {label}")
    print(f"all {len(cases)} DBM witness negative controls rejected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", type=Path, default=Path("antt-linux"))
    parser.add_argument("--test", action="store_true", help="also run negative controls")
    args = parser.parse_args()
    # Confirm the checked predicate matches dbm_witness.rt verbatim.
    source = (Path(__file__).resolve().parent / "dbm_witness.rt").read_text()
    if "if (a >= 0) == (b >= 0) && (s >= 0) != (a >= 0)" not in source:
        raise ValueError("dbm_witness.rt overflow guard changed; update verify-dbm-witness.py")
    LEAVES["check_module"](args.checker.resolve(), MODULE, DECLS)
    print(f"checked {DECLS} DBM witness soundness declarations, source SHA256 {sha256(source.encode()).hexdigest()}", flush=True)
    if args.test:
        controls(args.checker.resolve())
