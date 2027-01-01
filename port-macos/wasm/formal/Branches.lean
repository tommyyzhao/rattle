-- SPDX-License-Identifier: Apache-2.0
import Std
namespace Branches

-- Both engines shift a word left in 32 bits, interpret the result as
-- signed, then shift right arithmetically. The field may have opcode
-- bits above it. Work in integers before converting to the guest PC.
def sx (raw : Int) (bits : Nat) : Int :=
  let scale : Int := 2^(32-bits)
  let x := (raw * scale) % 2^32
  (if x ≥ 2^31 then x - 2^32 else x) / scale

-- Architectural displacement from the low field and its own sign bit.
def displacement (raw : Int) (bits : Nat) : Int :=
  let field := raw % 2^bits
  if field ≥ 2^(bits-1) then (field - 2^bits)*4 else field*4

theorem signed (raw : Int) (bits : Nat) (width : bits = 19 ∨ bits = 26) :
    sx raw bits * 4 = displacement raw bits := by
  rcases width with rfl | rfl <;> simp [sx, displacement] <;> split <;> (first | omega | split <;> omega)

def address (pc off : Int) : Int := (pc + off) % 2^64

theorem target (pc raw : Int) (bits : Nat) (width : bits = 19 ∨ bits = 26)
    (lo : 0 ≤ pc) (hi : pc < 2^32) :
    let delta := sx raw bits * 4;
    let dest := pc + delta;
    -(2^53) < dest ∧ dest < 2^53 ∧
    dest % 2^64 = address pc (displacement raw bits) ∧
    (pc + (sx raw bits % 2^64)*4) % 2^64 = address pc (displacement raw bits) := by
  dsimp only
  unfold address
  rw [← signed raw bits width]
  have range : -(2^27) ≤ sx raw bits * 4 ∧ sx raw bits * 4 < 2^27 := by
    rw [signed raw bits width]
    rcases width with rfl | rfl <;> simp [displacement] <;> split <;> omega
  refine ⟨by omega, by omega, rfl, ?_⟩
  simp [Int.add_emod, Int.mul_emod]

-- B and BL are only compiled when the recorded successor agrees with
-- the signed jump. A linked branch saves the address after the call.
def direct (pc raw predicted lr : Int) (link : Bool) : Option (Int × Int) :=
  if predicted = pc + sx raw 26 * 4 then
    some (predicted, if link then pc+4 else lr)
  else none

theorem direct_step (pc raw predicted lr : Int) (link : Bool)
    (lo : 0 ≤ pc) (hi : pc < 2^32) (pl : 0 ≤ predicted) (ph : predicted < 2^32) :
    direct pc raw predicted lr link =
    if predicted = address pc (displacement raw 26) then
      some (address pc (displacement raw 26), if link then address pc 4 else lr)
    else none := by
  obtain ⟨lower, upper, eq, _⟩ := target pc raw 26 (by decide) lo hi
  have next : address pc 4 = pc+4 := Int.emod_eq_of_lt (by omega) (by omega)
  rw [direct, next, ← eq]
  have same : predicted = pc + sx raw 26 * 4 ↔
      predicted = (pc + sx raw 26 * 4) % 2^64 := by omega
  simp only [same]
  split
  · rename_i h
    rw [h]
  · rfl

-- Actual branch instruction semantics at index j. A side exit pays for
-- the prefix including this branch. Continuing defers payment to the
-- next exit or complete turn. This fragment never performs the next fetch.
structure Outcome where
  pc : Int
  charged : Nat
  deriving DecidableEq

def trace (pc jump predicted : Int) (taken : Bool) (j : Nat) : Option Outcome :=
  if predicted ≠ jump ∧ predicted ≠ pc+4 then none
  else if jump = pc+4 then some ⟨predicted, 0⟩
  else
    let invert := decide (predicted = jump)
    let exit := if invert then !taken else taken
    let alternate := if invert then pc+4 else jump
    if exit then some ⟨alternate % 2^64, j+1⟩ else some ⟨predicted, 0⟩

theorem transfer (pc jump predicted : Int) (taken : Bool) (j : Nat)
    (ok : predicted = jump ∨ predicted = pc+4)
    (lo : 0 ≤ predicted) (hi : predicted < 2^32) :
    let actual := if taken then jump else pc+4;
    trace pc jump predicted taken j =
      some ⟨actual % 2^64, if predicted = actual then 0 else j+1⟩ := by
  have small : predicted % 18446744073709551616 = predicted := Int.emod_eq_of_lt lo (by omega)
  by_cases same : jump = pc+4
  · subst jump
    have h : predicted = pc+4 := by omega
    subst predicted
    simp [trace, small]
  · have different := Ne.symm same
    rcases ok with rfl | rfl <;> cases taken <;> simp [trace, same, different, small]

theorem conditional (pc raw predicted : Int) (taken : Bool) (j : Nat)
    (ok : predicted = pc + sx raw 19 * 4 ∨ predicted = pc + 4)
    (lo : 0 ≤ predicted) (hi : predicted < 2^32) :
    let dest := pc + (if taken then displacement raw 19 else 4);
    trace pc (pc + sx raw 19 * 4) predicted taken j =
      some ⟨dest % 2^64, if predicted = dest then 0 else j+1⟩ := by
  rw [transfer _ _ _ _ _ ok lo hi, signed raw 19 (by decide)]
  cases taken <;> rfl

-- A negative or above-memory target never becomes fetchable by wrapping
-- or truncating to the low 32 bits in the modeled resume check.
def fetchable (limit dest : Int) : Prop :=
  2097152 ≤ dest ∧ dest + 4 ≤ limit

theorem resume (pc raw limit : Int) (bits : Nat) (width : bits = 19 ∨ bits = 26)
    (lo : 0 ≤ pc) (hi : pc < 2^32) (cap : limit ≤ 2^32) :
    fetchable limit (address pc (displacement raw bits)) ↔
    fetchable limit (pc + sx raw bits * 4) := by
  obtain ⟨lower, upper, eq, _⟩ := target pc raw bits width lo hi
  rw [← eq]
  unfold fetchable
  omega

-- Signed LEB128 for the alternate PC immediate. Each recursive step
-- corresponds to the arithmetic shift and seven-bit mask in constant().
def encode : Nat → Int → List Int
  | 0, _ => []
  | k+1, n => if -64 ≤ n ∧ n < 64 then [n%128]
              else (128+n%128) :: encode k (n/128)

def read : List Int → Option (Int × List Int)
  | [] => none
  | x :: rest => do
    guard (0 ≤ x ∧ x < 256)
    if x < 128 then return (if x < 64 then x else x-128, rest)
    let (hi, suffix) ← read rest
    return (x-128 + hi*128, suffix)

theorem roundtrip (k : Nat) (n : Int) (tail : List Int)
    (fits : -(64*128^k) ≤ n ∧ n < 64*128^k) :
    read (encode (k+1) n ++ tail) = some (n, tail) := by
  induction k generalizing n with
  | zero =>
    simp at fits
    simp [encode, fits, read, guard, show 0 ≤ n%128 by omega, show n%128 < 256 by omega, show n%128 < 128 by omega]
    split <;> omega
  | succ k ih =>
    by_cases small : -64 ≤ n ∧ n < 64
    · simp [encode, small, read, guard, show 0 ≤ n%128 by omega, show n%128 < 256 by omega, show n%128 < 128 by omega]
      split <;> omega
    · rw [Int.pow_succ, ← Int.mul_assoc] at fits
      have step := ih (n/128) (by omega)
      rw [encode, ite_eq_right small]
      simp [read, guard, show 0 ≤ 128+n%128 by omega,
        show 128+n%128 < 256 by omega, show ¬128+n%128 < 128 by omega, step]
      omega

theorem immediate (pc raw : Int) (taken : Bool) (tail : List Int)
    (lo : 0 ≤ pc) (hi : pc < 2^32) :
    let dest := pc + (if taken then sx raw 19 * 4 else 4);
    read (encode 5 dest ++ tail) =
      some (pc + (if taken then displacement raw 19 else 4), tail) := by
  dsimp only
  rw [signed raw 19 (by decide)]
  apply roundtrip 4
  simp [displacement]
  split <;> (first | omega | split <;> omega)

#print axioms target
#print axioms direct_step
#print axioms conditional
#print axioms resume
#print axioms immediate
end Branches
