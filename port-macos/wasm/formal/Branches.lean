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

namespace Compare

-- Captured from compareBranch. Rows are CBZ W, CBNZ W, CBZ X, CBNZ X.
def code : List (List (List Nat)) := [
  [[32,1,167,69],[32,2,167,69],[32,3,167,69],[32,4,167,69],[32,5,167,69],[32,6,167,69],[32,7,167,69],[32,8,167,69],[32,9,167,69],[32,10,167,69],[32,11,167,69],[32,12,167,69],[32,13,167,69],[32,14,167,69],[32,15,167,69],[32,16,167,69],[32,17,167,69],[32,18,167,69],[32,19,167,69],[32,20,167,69],[32,21,167,69],[32,22,167,69],[32,23,167,69],[32,24,167,69],[32,25,167,69],[32,26,167,69],[32,27,167,69],[32,28,167,69],[32,29,167,69],[32,30,167,69],[32,31,167,69],[66,0,167,69]],
  [[32,1,167,69,69],[32,2,167,69,69],[32,3,167,69,69],[32,4,167,69,69],[32,5,167,69,69],[32,6,167,69,69],[32,7,167,69,69],[32,8,167,69,69],[32,9,167,69,69],[32,10,167,69,69],[32,11,167,69,69],[32,12,167,69,69],[32,13,167,69,69],[32,14,167,69,69],[32,15,167,69,69],[32,16,167,69,69],[32,17,167,69,69],[32,18,167,69,69],[32,19,167,69,69],[32,20,167,69,69],[32,21,167,69,69],[32,22,167,69,69],[32,23,167,69,69],[32,24,167,69,69],[32,25,167,69,69],[32,26,167,69,69],[32,27,167,69,69],[32,28,167,69,69],[32,29,167,69,69],[32,30,167,69,69],[32,31,167,69,69],[66,0,167,69,69]],
  [[32,1,80],[32,2,80],[32,3,80],[32,4,80],[32,5,80],[32,6,80],[32,7,80],[32,8,80],[32,9,80],[32,10,80],[32,11,80],[32,12,80],[32,13,80],[32,14,80],[32,15,80],[32,16,80],[32,17,80],[32,18,80],[32,19,80],[32,20,80],[32,21,80],[32,22,80],[32,23,80],[32,24,80],[32,25,80],[32,26,80],[32,27,80],[32,28,80],[32,29,80],[32,30,80],[32,31,80],[66,0,80]],
  [[32,1,80,69],[32,2,80,69],[32,3,80,69],[32,4,80,69],[32,5,80,69],[32,6,80,69],[32,7,80,69],[32,8,80,69],[32,9,80,69],[32,10,80,69],[32,11,80,69],[32,12,80,69],[32,13,80,69],[32,14,80,69],[32,15,80,69],[32,16,80,69],[32,17,80,69],[32,18,80,69],[32,19,80,69],[32,20,80,69],[32,21,80,69],[32,22,80,69],[32,23,80,69],[32,24,80,69],[32,25,80,69],[32,26,80,69],[32,27,80,69],[32,28,80,69],[32,29,80,69],[32,30,80,69],[32,31,80,69],[66,0,80,69]]
]

-- Classifier used in loops.mjs and a separate ISA field specification.
def classify (op : Nat) : Option Nat :=
  if op &&& 126 = 52 then some (2*(op/128) + op%2) else none

theorem opcode : ∀ op : Fin 256, classify op.val =
    if op.val / 2 % 64 = 26 then some (2*(op.val/128) + op.val%2) else none := by
  decide +kernel

def decode (w : Nat) : Option (Nat × Nat × Nat) :=
  (classify (w/2^24)).map fun k => (k, w/32 % 2^19, w % 32)

theorem fields (w : Nat) (bound : w < 2^32) :
    decode w = if w / 2^25 % 64 = 26 then
      some (2*(w/2^31) + w/2^24%2, w/32 % 2^19, w%32) else none := by
  have h := opcode ⟨w/2^24, by omega⟩
  unfold decode
  rw [h]
  simp [Nat.div_div_eq_div_mul]

abbrev Word := BitVec 64
inductive Slot where
  | wide (x : Word)
  | narrow (x : BitVec 32)
open Slot

def flag (p : Bool) : Slot := narrow (if p then 1 else 0)

-- Local zero is fuel. X0 through X30 live in locals 1 through 31.
def run (regs : Nat → Word) : List Nat → List Slot → Option (List Slot)
  | [], s => some s
  | 32 :: (r+1) :: cs, s => if r < 31 then run regs cs (wide (regs r) :: s) else none
  | 66 :: 0 :: cs, s => run regs cs (wide 0 :: s)
  | 167 :: cs, wide x :: s => run regs cs (narrow (x.setWidth 32) :: s)
  | 80 :: cs, wide x :: s => run regs cs (flag (x == 0) :: s)
  | 69 :: cs, narrow x :: s => run regs cs (flag (x == 0) :: s)
  | _, _ => none

def bytes (k r : Nat) :=
  (if r = 31 then [66,0] else [32,r+1]) ++
  (if k < 2 then [167,69] else [80]) ++
  (if k%2 = 1 then [69] else [])

theorem emitted : ∀ k : Fin 4, ∀ r : Fin 32,
    (code[k.val]?.bind fun row => row[r.val]?) = some (bytes k.val r.val) := by
  decide +kernel

-- The reference test uses natural numbers. It ignores the supplied value
-- of register 31 and checks the low word for W instructions.
def taken (k r : Nat) (regs : Nat → Word) : Bool :=
  let x := if r = 31 then 0 else (regs r).toNat
  let value := if k < 2 then x % 2^32 else x
  if k%2 = 1 then value != 0 else value == 0

theorem execute (k r : Nat) (hr : r < 32) (regs : Nat → Word) (s : List Slot) :
    run regs (bytes k r) s = some (flag (taken k r regs) :: s) := by
  have eq64 : (regs r == 0) = ((regs r).toNat == 0) := by
    apply Bool.eq_iff_iff.mpr
    rw [beq_iff_eq, beq_iff_eq, ← BitVec.toNat_inj]; rfl
  have eq32 : ((regs r).setWidth 32 == 0) = ((regs r).toNat % 2^32 == 0) := by
    apply Bool.eq_iff_iff.mpr
    simp only [beq_iff_eq, ← BitVec.toNat_inj,
      BitVec.toNat_setWidth]
    rfl
  by_cases zr : r = 31
  · subst r
    by_cases w : k < 2 <;> by_cases nz : k%2 = 1 <;> simp [bytes, taken, w, nz, run, flag]
  · have index : r < 31 := by omega
    by_cases w : k < 2 <;> by_cases nz : k%2 = 1 <;>
      simp only [bytes, taken, zr, index, w, nz, ite_true, ite_false, List.cons_append,
        List.nil_append, run, flag, eq64, eq32] <;> simp <;> split <;> simp_all

def predicate (w : Nat) (regs : Nat → Word) (s : List Slot) := do
  let (k, _, r) ← decode w
  let row ← code[k]?
  let cs ← row[r]?
  run regs cs s

theorem refinement (w : Nat) (bound : w < 2^32) (regs : Nat → Word) (s : List Slot) :
    predicate w regs s =
      if w / 2^25 % 64 = 26 then
        some (flag (taken (2*(w/2^31) + w/2^24%2) (w%32) regs) :: s)
      else none := by
  unfold predicate
  rw [fields w bound]
  split
  · let k : Fin 4 := ⟨2*(w/2^31) + w/2^24%2, by omega⟩
    let r : Fin 32 := ⟨w%32, by omega⟩
    have h := emitted k r
    change (code[k.val]?.bind fun row => row[r.val]?.bind fun cs => run regs cs s) = _
    rw [← Option.bind_assoc, h]
    exact execute k.val r.val r.isLt regs s
  · rfl

#print axioms refinement

-- Compose the predicate with the W7 exit model. A continued trace
-- defers the charge until its next exit or complete turn.
def step (w : Nat) (regs : Nat → Word) (pc predicted : Int) (j : Nat) : Option Branches.Outcome := do
  let [narrow test] ← predicate w regs [] | none
  Branches.trace pc (pc + Branches.sx (w/32 : Nat) 19 * 4) predicted (test != 0) j

theorem branch (w : Nat) (bound : w < 2^32) (op : w / 2^25 % 64 = 26)
    (regs : Nat → Word) (pc predicted : Int) (j : Nat)
    (ok : predicted = pc + Branches.sx (w/32 : Nat) 19 * 4 ∨ predicted = pc + 4)
    (lo : 0 ≤ predicted) (hi : predicted < 2^32) :
    let take := taken (2*(w/2^31) + w/2^24%2) (w%32) regs;
    let dest := pc + (if take then Branches.displacement (w/32 : Nat) 19 else 4);
    step w regs pc predicted j =
      some ⟨dest % 2^64, if predicted = dest then 0 else j+1⟩ := by
  unfold step
  rw [refinement w bound]
  simp only [op, ite_true]
  cases h : taken (2*(w/2^31) + w/2^24%2) (w%32) regs
  · exact Branches.conditional pc _ predicted false j ok lo hi
  · exact Branches.conditional pc _ predicted true j ok lo hi

#print axioms branch
end Compare
