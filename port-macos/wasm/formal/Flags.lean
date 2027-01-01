-- SPDX-License-Identifier: Apache-2.0
import Std

namespace Flags
abbrev W := BitVec 64

theorem sign (x : W) : (x >>> 63) = (if x.msb then 1 else 0) := by
  apply BitVec.eq_of_toNat_eq
  rw [BitVec.toNat_ushiftRight, Nat.shiftRight_eq_div_pow, BitVec.msb_eq_decide]
  have bound := x.isLt
  simp only [decide_eq_true_eq]
  split <;> simp <;> omega

theorem negative (x : W) : (x >>> 60 &&& 8#64) = (if x.msb then 8 else 0) := by
  ext i hi
  by_cases h : i = 3
  · subst i
    simp [BitVec.msb_eq_getLsbD_last, BitVec.getLsbD_eq_getElem]
    split <;> simp_all
  · have z : (8#64)[i] = false := by
      change (8#64).getLsbD i = false
      have : 8#64 = 1#64 <<< 3 := by decide
      rw [this]
      rw [BitVec.getLsbD_shiftLeft]
      simp
      omega
    split <;> simp [z]

theorem carry (a b : W) : ((a+b).ult a = true) ↔ 2^64 ≤ a.toNat+b.toNat := by
  rw [BitVec.ult_iff_toNat_lt, BitVec.toNat_add]
  have ha := a.isLt
  have hb := b.isLt
  omega

-- Packed Wasm operations from the ADDS/SUBS branch of compileLoop.
def jit (sub : Bool) (a b : W) : W :=
  let r := if sub then a-b else a+b
  let c := if sub then !(a.ult b) else r.ult a
  (r >>> 60 &&& 8#64) ||| (if r = 0 then 4#64 else 0) |||
    (if c then 2#64 else 0) ||| (((a ^^^ r) &&& (b ^^^ (if sub then a else r))) >>> 63)

-- Carry on addition, no borrow on subtraction. Signed overflow requires
-- a sign change from the first operand and the appropriate input signs.
def spec (sub : Bool) (a b : W) : W :=
  let r := if sub then a-b else a+b
  let c := if sub then b.toNat ≤ a.toNat else 2^64 ≤ a.toNat+b.toNat
  let v := (a.msb != r.msb) && ((a.msb != b.msb) == sub)
  (if r.msb then 8 else 0) ||| (if r = 0 then 4#64 else 0) |||
    (if c then 2#64 else 0) ||| (if v then 1 else 0)

theorem overflow (sub x y r : Bool) :
    ((x ^^ r) && (y ^^ (if sub then x else r))) =
    ((x != r) && ((x != y) == sub)) := by
  cases sub <;> cases x <;> cases y <;> cases r <;> rfl

theorem exact_flags (sub : Bool) (a b : W) : jit sub a b = spec sub a b := by
  have noBorrow : (!(a.ult b)) = true ↔ b.toNat ≤ a.toNat := by
    simp [BitVec.ult, Nat.not_lt]
  unfold jit spec
  dsimp only
  rw [negative, sign, BitVec.msb_and, BitVec.msb_xor, BitVec.msb_xor]
  have distribute : (if sub then a else if sub then a-b else a+b).msb =
      (if sub then a.msb else (if sub then a-b else a+b).msb) := by split <;> rfl
  rw [distribute, overflow]
  cases sub <;> simp only [Bool.false_eq_true, ite_false, ite_true, noBorrow, carry]

-- vm.rs implements subtraction as addition with a complemented operand
-- and carry-in. The caller requests an NZCV update for ADDS and SUBS.
def interp (sub : Bool) (a b : W) : W × W :=
  let y := if sub then ~~~b else b
  let r := a + y + (if sub then 1#64 else 0)
  let c := r.ult a || (sub && r == a)
  (r, (r >>> 60 &&& 8#64) ||| (if r = 0 then 4#64 else 0) |||
      (if c then 2#64 else 0) ||| (((a ^^^ r) &&& (y ^^^ r)) >>> 63))

theorem subCarry (a b : W) :
    ((a-b).ult a || (a-b == a)) = !(a.ult b) := by
  apply Bool.eq_iff_iff.mpr
  simp only [Bool.or_eq_true, BitVec.ult_iff_toNat_lt, beq_iff_eq, Bool.not_eq_true',
    ← Bool.not_eq_true, BitVec.toNat_sub]
  have ha := a.isLt
  have hb := b.isLt
  rw [← BitVec.toNat_inj, BitVec.toNat_sub]
  omega

theorem subSign (x y r : Bool) : ((x ^^ r) && ((!y) ^^ r)) =
    ((x ^^ r) && (y ^^ x)) := by cases x <;> cases y <;> cases r <;> rfl

theorem refinement (sub : Bool) (a b : W) :
    interp sub a b = (if sub then a-b else a+b, jit sub a b) ∧
    jit sub a b = spec sub a b := by
  refine ⟨?_, exact_flags sub a b⟩
  cases sub
  · simp [interp, jit]
  · have diff : a + ~~~b + 1#64 = a-b := by
      rw [BitVec.add_assoc, ← BitVec.neg_eq_not_add, BitVec.sub_eq_add_neg]
    simp only [interp, jit, ite_true, diff, Bool.true_and, subCarry]
    rw [sign, sign, BitVec.msb_and, BitVec.msb_and, BitVec.msb_xor,
        BitVec.msb_xor, BitVec.msb_xor, BitVec.msb_not]
    rw [show decide (0 < 64) = true from rfl, Bool.true_and, subSign]

#print axioms refinement
end Flags
