-- SPDX-License-Identifier: Apache-2.0
import Std
namespace Conditions

-- Exact fragments returned by conditionCode, ordered by the low nibble.
def code : List (List Nat) := [[32, 32, 66, 4, 131, 80, 69], [32, 32, 66, 4, 131, 80, 69, 69], [32, 32, 66, 2, 131, 80, 69], [32, 32, 66, 2, 131, 80, 69, 69], [32, 32, 66, 8, 131, 80, 69], [32, 32, 66, 8, 131, 80, 69, 69], [32, 32, 66, 1, 131, 80, 69], [32, 32, 66, 1, 131, 80, 69, 69], [32, 32, 66, 2, 131, 80, 69, 32, 32, 66, 4, 131, 80, 69, 69, 113], [32, 32, 66, 2, 131, 80, 69, 32, 32, 66, 4, 131, 80, 69, 69, 113, 69], [32, 32, 66, 8, 131, 80, 69, 32, 32, 66, 1, 131, 80, 69, 70], [32, 32, 66, 8, 131, 80, 69, 32, 32, 66, 1, 131, 80, 69, 70, 69], [32, 32, 66, 4, 131, 80, 69, 69, 32, 32, 66, 8, 131, 80, 69, 32, 32, 66, 1, 131, 80, 69, 70, 113], [32, 32, 66, 4, 131, 80, 69, 69, 32, 32, 66, 8, 131, 80, 69, 32, 32, 66, 1, 131, 80, 69, 70, 113, 69], [65, 1], [65, 1]]

-- The only i32 values in this fragment are comparison results and 1.
inductive Slot where
  | word (x : Nat)
  | bit (x : Bool)
  deriving DecidableEq
open Slot

-- Local 32 contains the zero-extended NZCV nibble. The accepted i64
-- constants are positive one-byte signed LEBs. All intermediates fit.
def run (flags : Nat) : List Nat → List Slot → Option (List Slot)
  | [], s => some s
  | 32 :: 32 :: cs, s => run flags cs (word flags :: s)
  | 66 :: x :: cs, s => if x < 64 then run flags cs (word x :: s) else none
  | 65 :: 1 :: cs, s => run flags cs (bit true :: s)
  | 131 :: cs, word y :: word x :: s => run flags cs (word (x &&& y) :: s)
  | 80 :: cs, word x :: s => run flags cs (bit (x == 0) :: s)
  | 69 :: cs, bit x :: s => run flags cs (bit (!x) :: s)
  | 70 :: cs, bit y :: bit x :: s => run flags cs (bit (x == y) :: s)
  | 113 :: cs, bit y :: bit x :: s => run flags cs (bit (x && y) :: s)
  | _, _ => none

-- Independent definitions in architectural order EQ NE CS CC MI PL VS VC
-- HI LS GE LT GT LE AL NV. Both final encodings are unconditional.
def holds (cond flags : Nat) : Bool :=
  let n := flags.testBit 3
  let z := flags.testBit 2
  let c := flags.testBit 1
  let v := flags.testBit 0
  match cond with
  | 0 => z
  | 1 => !z
  | 2 => c
  | 3 => !c
  | 4 => n
  | 5 => !n
  | 6 => v
  | 7 => !v
  | 8 => c && !z
  | 9 => !c || z
  | 10 => n == v
  | 11 => n != v
  | 12 => !z && (n == v)
  | 13 => z || (n != v)
  | _ => true

set_option maxHeartbeats 2000000 in
theorem decoded : ∀ c f : Fin 16,
    (code[c.val]?.bind fun bytes => run f.val bytes []) = some [bit (holds c.val f.val)] := by
  decide +kernel

-- A successful fragment neither inspects nor consumes the operands already
-- on the stack, including the two candidate values waiting for select.
theorem extend (f : Nat) (cs : List Nat) (s out tail : List Slot)
    (h : run f cs s = some out) : run f cs (s ++ tail) = some (out ++ tail) := by
  induction cs, s using run.induct f <;> simp only [run, List.cons_append] at *
  all_goals first | contradiction | solve_by_elim | simp_all
  omega

theorem predicate (c f : Fin 16) (s : List Slot) :
    (code[c.val]?.bind fun bytes => run f.val bytes s) =
      some (bit (holds c.val f.val) :: s) := by
  have h := decoded c f
  cases hx : code[c.val]? with
  | none => simp [hx] at h
  | some bytes =>
    simp [hx] at h
    exact extend f.val bytes [] _ s h

#print axioms predicate
end Conditions
