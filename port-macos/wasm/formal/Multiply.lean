-- SPDX-License-Identifier: Apache-2.0
-- UMULH implemented with four i64.mul operations and two separate carries.
namespace Multiply

abbrev radix : Nat := 4294967296
def lo (x : Nat) := x % radix
def hi (x : Nat) := x / radix

def middle (x y : Nat) := hi (lo x * lo y) + hi x * lo y
def cross (x y : Nat) := lo (middle x y) + lo x * hi y
def upper (x y : Nat) := hi x * hi y + hi (middle x y) + hi (cross x y)

theorem expand (a b c d : Nat) :
    (a + radix*b) * (c + radix*d) =
      a*c + radix*(b*c + a*d) + radix*radix*(b*d) := by
  grind

theorem exactHigh (x y : Nat) : upper x y = x*y / 2^64 := by
  have decomp : x*y =
      lo x*lo y + radix*(hi x*lo y + lo x*hi y) + radix*radix*(hi x*hi y) := by
    rw [← expand]
    simp [lo, hi, Nat.mod_add_div]
  rw [decomp]
  unfold upper cross middle hi lo radix
  omega

theorem bounds (x y : Nat) (hx : x < 2^64) (hy : y < 2^64) :
    lo x * lo y < 2^64 ∧ middle x y < 2^64 ∧ cross x y < 2^64 ∧ upper x y < 2^64 := by
  have xl : lo x ≤ radix-1 := by unfold lo radix; omega
  have xh : hi x ≤ radix-1 := by unfold hi radix; omega
  have yl : lo y ≤ radix-1 := by unfold lo radix; omega
  have yh : hi y ≤ radix-1 := by unfold hi radix; omega
  have ll := Nat.mul_le_mul xl yl
  have hl := Nat.mul_le_mul xh yl
  have lh := Nat.mul_le_mul xl yh
  have prod := Nat.mul_le_mul (Nat.le_of_lt_succ (show x < (2^64-1)+1 by omega))
    (Nat.le_of_lt_succ (show y < (2^64-1)+1 by omega))
  rw [exactHigh]
  unfold cross middle hi lo radix at *
  omega

#print axioms exactHigh
#print axioms bounds
end Multiply

namespace Multiply

-- Stack semantics for the straight-line integer fragment. lo is
-- i32.wrap_i64 followed by i64.extend_i32_u. hi is i64.shr_u by 32.
def mul (a b : Nat) := (a*b) % 2^64
def add (a b : Nat) := (a+b) % 2^64

def wasm (x y : Nat) :=
  let r := add (hi (mul (lo x) (lo y))) (mul (hi x) (lo y))
  let carry := hi (add (lo r) (mul (lo x) (hi y)))
  add (add (mul (hi x) (hi y)) (hi r)) carry

theorem refinement (x y : Nat) (hx : x < 2^64) (hy : y < 2^64) :
    wasm x y = (x*y) / 2^64 := by
  obtain ⟨ll, mid, cr, top⟩ := bounds x y hx hy
  have hl : hi x * lo y < 2^64 := by unfold middle at mid; omega
  have lh : lo x * hi y < 2^64 := by unfold cross at cr; omega
  have hh : hi x * hi y < 2^64 := by unfold upper at top; omega
  have sub : hi x * hi y + hi (middle x y) < 2^64 := by unfold upper at top; omega
  rw [← exactHigh]
  unfold wasm mul add
  simp only [Nat.mod_eq_of_lt ll, Nat.mod_eq_of_lt hl, Nat.mod_eq_of_lt lh, Nat.mod_eq_of_lt hh]
  unfold upper cross middle at *
  simp only [Nat.mod_eq_of_lt mid, Nat.mod_eq_of_lt cr, Nat.mod_eq_of_lt sub, Nat.mod_eq_of_lt top]

#print axioms refinement
end Multiply

namespace Multiply

-- Concrete local numbers for the invoice trace's 0x9bc17c11
-- (UMULH X17, X0, X1). R is temporary local 35. The final local.set
-- writes X17. The evaluator rejects an unmatched suffix or spare operands.
def fragment : List Nat := [
  32,1,167,173,32,2,167,173,126,66,32,136,
  32,1,66,32,136,32,2,167,173,126,124,33,35,
  32,1,66,32,136,32,2,66,32,136,126,32,35,66,32,136,124,
  32,35,167,173,32,1,167,173,32,2,66,32,136,126,124,66,32,136,124,33,18]

def execute (x y : Nat) : List Nat → List Nat → Nat → Option Nat
  | 32::1::cs, s, r => execute x y cs (x::s) r
  | 32::2::cs, s, r => execute x y cs (y::s) r
  | 32::35::cs, s, r => execute x y cs (r::s) r
  | 33::35::cs, a::s, _ => execute x y cs s a
  | 167::173::cs, a::s, r => execute x y cs (lo a::s) r
  | 66::32::136::cs, a::s, r => execute x y cs (hi a::s) r
  | 126::cs, b::a::s, r => execute x y cs (mul a b::s) r
  | 124::cs, b::a::s, r => execute x y cs (add a b::s) r
  | [33,18], [a], _ => some a
  | _, _, _ => none

theorem invoice (x y scratch : Nat) (hx : x < 2^64) (hy : y < 2^64) :
    execute x y fragment [] scratch = some (x*y / 2^64) := by
  rw [← refinement x y hx hy]
  rfl

#print axioms invoice
end Multiply
