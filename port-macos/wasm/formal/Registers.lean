-- SPDX-License-Identifier: Apache-2.0
-- Register-only, unshifted A64 operations. No SP or flag writes.
namespace Registers
open Frame

inductive Op where
  | add | sub | band | bor | xor | madd | msub | udiv | sdiv

structure Inst where
  op : Op
  d : Nat
  n : Nat
  m : Nat
  acc : Nat

def opcode (w : Nat) : Option Op :=
  let tag := w / 0x200000
  let field := w / 1024 % 64
  match tag, field with
    | 0x458, 0 => some Op.add
    | 0x658, 0 => some Op.sub
    | 0x450, 0 => some Op.band
    | 0x550, 0 => some Op.bor
    | 0x650, 0 => some Op.xor
    | 0x4d8, k => some (if k < 32 then Op.madd else Op.msub)
    | 0x4d6, 2 => some Op.udiv
    | 0x4d6, 3 => some Op.sdiv
    | _, _ => none

def decode (w : Nat) : Option Inst := do
  let field := w / 1024 % 64
  let op ← opcode w
  return ⟨op, w%32, w/32%32, w/65536%32, field%32⟩

def arm (op : Op) (a b c : Word) : Word :=
  match op with
  | .add => a+b
  | .sub => a-b
  | .band => a &&& b
  | .bor => a ||| b
  | .xor => a ^^^ b
  | .madd => c+a*b
  | .msub => c-a*b
  | .udiv => a/b
  | .sdiv => a.sdiv b

def step (mem : Bank) (i : Inst) : Bank :=
  let value := arm i.op (operand mem i.n) (operand mem i.m) (operand mem i.acc)
  fun off => if i.d ≠ 31 ∧ off = 8*i.d then value else mem off

-- Typed expressions for a fragment of core Wasm. Only the selected
-- branch executes. A trapping binary operator has no result.
inductive Expr where
  | zero
  | get (k : Nat)
  | binary (code : Nat) (lhs rhs : Expr)
  | branch (minusOne : Bool) (test yes no : Expr)

def bytes : Expr → List Nat
  | .zero => [66,0]
  | .get k => [32,k]
  | .binary op a b => bytes a ++ bytes b ++ [op]
  | .branch neg t y n => bytes t ++ (if neg then [66,127,81] else [80]) ++
      [4,126] ++ bytes y ++ [5] ++ bytes n ++ [11]

def binary (op : Nat) (a b : Word) : Option Word :=
  match op with
  | 124 => some (a+b)
  | 125 => some (a-b)
  | 126 => some (a*b)
  | 127 => if b = 0 ∨ (a = 0x8000000000000000 ∧ b = -1) then none else some (a.sdiv b)
  | 128 => if b = 0 then none else some (a/b)
  | 131 => some (a &&& b)
  | 132 => some (a ||| b)
  | 133 => some (a ^^^ b)
  | _ => none

def eval (ls : Bank) : Expr → Option Word
  | .zero => some 0
  | .get k => some (ls k)
  | .binary op a b => do binary op (← eval ls a) (← eval ls b)
  | .branch neg t y n => do
    if (← eval ls t) = (if neg then -1 else 0) then eval ls y else eval ls n

def readReg (n : Nat) : Expr := if n = 31 then .zero else .get (n+1)

def lower (op : Op) (a b c : Expr) : Expr :=
  match op with
  | .add => .binary 124 a b
  | .sub => .binary 125 a b
  | .band => .binary 131 a b
  | .bor => .binary 132 a b
  | .xor => .binary 133 a b
  | .madd => .binary 124 c (.binary 126 a b)
  | .msub => .binary 125 c (.binary 126 a b)
  | .udiv => .branch false b .zero (.binary 128 a b)
  | .sdiv => .branch false b .zero (.branch true b (.binary 125 .zero a) (.binary 127 a b))

theorem negate (x : Word) : x.sdiv (-1) = 0-x := by
  rw [BitVec.sdiv_eq]
  cases h : x.msb <;> simp [show (18446744073709551615#64).msb = true from rfl]

theorem safe (op : Op) (ls : Bank) (x y z : Expr) (a b c : Word)
    (hx : eval ls x = some a) (hy : eval ls y = some b) (hz : eval ls z = some c) :
    eval ls (lower op x y z) = some (arm op a b c) := by
  cases op <;> simp [lower, eval, hx, hy, hz, binary, arm]
  · split <;> simp_all
  · by_cases h : b = 0#64
    · simp [h]
    by_cases k : b = 18446744073709551615#64
    · simp [k, show a.sdiv 18446744073709551615#64 = 0-a from negate a]
    simp [h,k]

abbrev Assignment := Option (Nat × Expr)
def emit (i : Inst) : Assignment :=
  if i.d = 31 then none else
    some (i.d+1,lower i.op (readReg i.n) (readReg i.m) (readReg i.acc))

def encode : Assignment → List Nat
  | none => []
  | some (k,e) => bytes e ++ [33,k]

def execute (ls : Bank) : Assignment → Option Bank
  | none => some ls
  | some (k,e) => do
    let v ← eval ls e
    return fun j => if j = k then v else ls j

theorem read (mem : Bank) (fuel : Word) (n : Nat) :
    eval (enter mem fuel) (readReg n) = some (operand mem n) := by
  by_cases h : n = 31 <;> simp [readReg,eval,enter,operand,h,Nat.mul_comm]

theorem one (i : Inst) (mem : Bank) (fuel : Word) :
    execute (enter mem fuel) (emit i) = some (enter (step mem i) fuel) := by
  by_cases h : i.d = 31
  · simp [emit,h,execute,step]
  simp only [emit, h, ↓reduceIte, execute,
    safe i.op _ _ _ _ _ _ _ (read mem fuel i.n) (read mem fuel i.m) (read mem fuel i.acc)]
  simp
  funext k
  simp only [enter,step,h,ne_eq,not_false_eq_true,true_and]
  by_cases z : k = 0
  · simp [z]
  simp [z,show ((k-1)*8 = 8*i.d) ↔ k = i.d+1 by omega]

def run : List Assignment → Bank → Option Bank
  | [], ls => some ls
  | a::rest, ls => (execute ls a).bind (run rest)

theorem sequence (xs : List Inst) (mem : Bank) (fuel : Word) :
    run (xs.map emit) (enter mem fuel) = some (enter (xs.foldl step mem) fuel) := by
  induction xs generalizing mem with
  | nil => rfl
  | cons i xs ih => simp [run,one,ih]

theorem writeback (xs : List Inst) (mem : Bank) (fuel : Word)
    (valid : ∀ i ∈ xs, i.d < 32) :
    (run (xs.map emit) (enter mem fuel)).map (commit mem) = some (xs.foldl step mem) := by
  rw [sequence, Option.map_some]
  congr 1
  funext off
  simp only [commit]
  split
  · simp only [enter,show off/8+1 ≠ 0 by omega, ↓reduceIte]
    rw [show (off/8+1-1)*8 = off by omega]
  · induction xs generalizing mem with
    | nil => rfl
    | cons i xs ih =>
      have d := valid i (by simp)
      rw [List.foldl_cons, ← ih (step mem i) (fun j hj => valid j (by simp [hj]))]
      simp [step,show ¬(i.d ≠ 31 ∧ off = 8*i.d) by omega]

def valid (i : Inst) : Prop := i.d < 32 ∧ i.n < 32 ∧ i.m < 32 ∧ i.acc < 32

theorem fields (words : List Nat) (xs : List Inst)
    (ok : words.mapM decode = some xs) : ∀ i ∈ xs, valid i := by
  induction words generalizing xs with
  | nil => cases Option.some.inj (show some [] = some xs from ok); simp
  | cons w ws ih =>
    simp only [List.mapM_cons, Option.bind_eq_some_iff,bind,pure] at ok
    obtain ⟨a,ha,ys,hy,r⟩ := ok
    cases Option.some.inj r
    intro i hi
    rcases List.mem_cons.mp hi with h | h
    · subst i
      simp only [decode,Option.bind_eq_some_iff,bind,pure] at ha
      obtain ⟨op,_,eq⟩ := ha
      cases Option.some.inj eq
      simp only [valid]
      exact ⟨Nat.mod_lt _ (by decide),Nat.mod_lt _ (by decide),
        Nat.mod_lt _ (by decide),Nat.mod_lt _ (by decide)⟩
    exact ih ys hy i h

theorem decoded (ws : List Nat) (xs : List Inst) (mem : Bank) (fuel : Word)
    (ok : ws.mapM decode = some xs) :
    (run (xs.map emit) (enter mem fuel)).map (commit mem) = some (xs.foldl step mem) := by
  exact writeback xs mem fuel (fun i hi => (fields ws xs ok i hi).1)

theorem remainder (a b : Word) : a - a/b*b = a%b := by
  rw [BitVec.sub_eq_iff_eq_add,BitVec.mul_comm]
  have h := congrArg (BitVec.ofNat 64) (Nat.mod_add_div a.toNat b.toNat)
  rw [BitVec.ofNat_add,BitVec.ofNat_mul,← BitVec.toNat_udiv,← BitVec.umod_def] at h
  simpa only [BitVec.ofNat_toNat,BitVec.setWidth_eq] using h.symm

def fast : List Inst := [⟨.udiv,16,0,1,2⟩,⟨.msub,2,16,1,0⟩,⟨.bor,0,31,16,0⟩]

-- The low-word path with divisor X1. Also covers zero, though the
-- compiler's fast-path precondition excludes it.
theorem quotient (mem : Bank) (fuel : Word) :
    ([0x9ac10810,0x9b018202,0xaa1003e0].mapM decode).bind (fun xs =>
      (run (xs.map emit) (enter mem fuel)).map fun ls =>
        (commit mem ls 0, commit mem ls 16, ls 0)) =
      some (mem 0 / mem 8, mem 0 % mem 8, fuel) := by
  have h : [0x9ac10810,0x9b018202,0xaa1003e0].mapM decode = some fast := rfl
  rw [h]
  simp [sequence,fast,step,arm,operand,enter,commit,remainder]

-- Read by test-registers.mjs. Both lists are checked by the kernel.
def sampleWords : List Nat := [2596341776, 2600567298, 2853176288, 2596342786, 2332098562, 3405840386, 2315321346, 3389063170, 2600565762, 2598308863, 2598309856]
def sampleBytes : List Nat := [32, 2, 80, 4, 126, 66, 0, 5, 32, 1, 32, 2, 128, 11, 33, 17, 32, 1, 32, 17, 32, 2, 126, 125, 33, 3, 66, 0, 32, 17, 132, 33, 1, 32, 2, 80, 4, 126, 66, 0, 5, 32, 2, 66, 127, 81, 4, 126, 66, 0, 32, 1, 125, 5, 32, 1, 32, 2, 127, 11, 11, 33, 3, 32, 1, 32, 2, 124, 33, 3, 32, 1, 32, 2, 125, 33, 3, 32, 1, 32, 2, 131, 33, 3, 32, 1, 32, 2, 133, 33, 3, 66, 0, 32, 1, 32, 2, 126, 124, 33, 3, 66, 0, 80, 4, 126, 66, 0, 5, 66, 0, 66, 127, 81, 4, 126, 66, 0, 66, 0, 125, 5, 66, 0, 66, 0, 127, 11, 11, 33, 1]

example : (sampleWords.mapM decode).map (fun xs => xs.flatMap (fun i => encode (emit i))) =
    some sampleBytes := by decide +kernel

#print axioms safe
#print axioms one
#print axioms sequence
#print axioms writeback
#print axioms fields
#print axioms decoded
#print axioms remainder
#print axioms quotient
end Registers
