-- SPDX-License-Identifier: Apache-2.0
-- Combined with Trace and Boundary by check.py.
namespace Access

-- Exact Wasm suffix after i32.wrap_i64. Each load uses memarg (0,0).
-- The two i32 loads need i64.extend_i32_u before assigning an X local.
def emit (size opc : Nat) : List Nat :=
  match size, opc with
  | 0, 2 => [0x30,0,0]
  | 1, 2 => [0x32,0,0]
  | 2, 2 => [0x34,0,0]
  | 0, 3 => [0x2c,0,0,0xad]
  | 1, 3 => [0x2e,0,0,0xad]
  | _, _ => []

-- x contains the low little-endian bytes read at the effective address.
-- Its bits above the selected width are arbitrary.
def execute (x : BitVec 64) : List Nat → Option Nat
  | [0x30,0,0] => some ((x.setWidth 8).signExtend 64).toNat
  | [0x32,0,0] => some ((x.setWidth 16).signExtend 64).toNat
  | [0x34,0,0] => some ((x.setWidth 32).signExtend 64).toNat
  | [0x2c,0,0,0xad] => some (((x.setWidth 8).signExtend 32).setWidth 64).toNat
  | [0x2e,0,0,0xad] => some (((x.setWidth 16).signExtend 32).setWidth 64).toNat
  | _ => none

-- Rust reads a narrow signed integer and casts modulo the destination
-- width. A W assignment leaves that unsigned residue in the X register.
def cast (x : BitVec 64) (size opc : Nat) : Nat :=
  ((x.setWidth (8 * 2^size)).toInt % (2 : Int)^(if opc = 3 then 32 else 64)).toNat

theorem signed (x : BitVec 64) (size opc : Nat)
    (valid : 2 ≤ opc ∧ opc ≤ 3 ∧ size + opc ≤ 4) :
    execute x (emit size opc) = some (cast x size opc) := by
  have choices : (size = 0 ∧ opc = 2) ∨ (size = 1 ∧ opc = 2) ∨ (size = 2 ∧ opc = 2) ∨
      (size = 0 ∧ opc = 3) ∨ (size = 1 ∧ opc = 3) := by omega
  rcases choices with ⟨rfl,rfl⟩|⟨rfl,rfl⟩|⟨rfl,rfl⟩|⟨rfl,rfl⟩|⟨rfl,rfl⟩ <;>
    simp [execute, emit, cast, BitVec.toNat_signExtend, BitVec.toNat_setWidth,
          BitVec.toInt_eq_toNat_cond, BitVec.msb_eq_decide] <;>
    split <;> split <;> omega

-- The guard runs in i64 before wrap_i64. A full memory32 has 65536 pages.
def guardOK (a pages w : Nat) : Prop :=
  ¬ (a < 0x400000 ∨ pages * 65536 - w < a)

instance (a pages w : Nat) : Decidable (guardOK a pages w) := by
  unfold guardOK
  infer_instance

theorem narrow (a : BitVec 64) (pages w : Nat)
    (hp : 64 ≤ pages ∧ pages ≤ 65536) (hw : 0 < w ∧ w ≤ 8) :
    guardOK a.toNat pages w ↔
      0x400000 ≤ a.toNat ∧ a.toNat + w ≤ pages * 65536 ∧
      (a.setWidth 32).toNat = a.toNat := by
  rw [BitVec.toNat_setWidth]
  unfold guardOK
  omega

def hits (a w lo hi : Nat) : Prop := a < hi ∧ lo - w < a

theorem overlap (a w lo hi : Nat) (hw : 0 < w) (hl : w ≤ lo) (hh : lo < hi) :
    hits a w lo hi ↔ ∃ p, a ≤ p ∧ p < a+w ∧ lo ≤ p ∧ p < hi := by
  unfold hits
  constructor
  · intro h
    exact ⟨max a lo, by omega⟩
  · rintro ⟨p,h⟩
    omega

def store (m : Nat → Nat) (a w v p : Nat) :=
  if a ≤ p ∧ p < a+w then v / 256^(p-a) % 256 else m p

theorem code (m : Nat → Nat) (a w lo hi pc v : Nat)
    (hw : 0 < w) (hl : w ≤ lo) (inside : lo ≤ pc ∧ pc+4 ≤ hi)
    (ok : ¬ hits a w lo hi) :
    Boundary.fetch (store m a w v) pc = Boundary.fetch m pc := by
  have same (p : Nat) (h : pc ≤ p ∧ p < pc+4) : store m a w v p = m p := by
    apply ite_eq_right
    intro h'
    exact ok ((overlap a w lo hi hw hl (by omega)).mpr ⟨p, by omega⟩)
  unfold Boundary.fetch
  rw [same pc (by omega), same (pc+1) (by omega), same (pc+2) (by omega), same (pc+3) (by omega)]

-- Writeback must not be committed on a retry. In particular a pre-index
-- retry recomputes the address from the original base exactly once.
abbrev Reg := BitVec 64

def step (base delta : Reg) (mode : Nat) : Reg × Reg :=
  let adjusted := base + delta
  (if mode = 1 then base else adjusted, if mode % 2 = 1 then adjusted else base)

def attempt (base delta : Reg) (mode pages w : Nat) : Option Reg × Reg :=
  let (a, next) := step base delta mode
  if guardOK a.toNat pages w then (some a, next) else (none, base)

theorem writeback (b d : Reg) (mode pages w : Nat) (hm : mode < 4) :
    let a := if mode = 1 then b else b+d
    let result := attempt b d mode pages w
    (result.1 = none → step result.2 d mode = step b d mode ∧ result.2 = b) ∧
    (guardOK a.toNat pages w →
      result = (some a, if mode = 1 ∨ mode = 3 then b+d else b)) := by
  have parity : mode % 2 = 1 ↔ mode = 1 ∨ mode = 3 := by omega
  by_cases h : guardOK (if mode = 1 then b else b+d).toNat pages w <;>
    simp only [attempt, step, parity, h, ↓reduceIte] <;> simp

-- Trace retries consume the prefix only. Retrying one instruction in the
-- interpreter must be affordable and consume exactly the branch-exit cost.
theorem retry (fuel n j : Nat) (entry : n ≤ fuel) (pos : j < n) :
    Trace.Run n fuel (fuel-j) j ∧ 0 < fuel-j ∧
    fuel-j-1 = fuel-Trace.cost n (.branch j) := by
  refine ⟨Trace.Run.leave fuel (.retry j) entry pos (by simp), by omega, ?_⟩
  simp [Trace.cost, Nat.sub_sub]

#print axioms signed
#print axioms narrow
#print axioms overlap
#print axioms code
#print axioms writeback
#print axioms retry
end Access

namespace Access

-- A successful STR followed by two writev slices from the same range.
-- No other writer may modify the memory between the store and the copies.
def bytes (v : Nat) := (List.range 8).map fun i => v / 256^i % 256

def copy (m : Nat → Nat) (a : Nat) (is : List Nat) := is.map fun i => m (a+i)

def send (m : Nat → Nat) (a split : Nat) (err : Bool) : List Streams.Event :=
  [⟨err, copy m a ((List.range 8).take split)⟩,
   ⟨err, copy m a ((List.range 8).drop split)⟩]

theorem gather (m : Nat → Nat) (a v split : Nat) :
    copy (store m a 8 v) a ((List.range 8).take split) ++
    copy (store m a 8 v) a ((List.range 8).drop split) = bytes v := by
  unfold copy bytes
  rw [← List.map_append, List.take_append_drop]
  apply List.map_congr_left
  intro i hi
  have lt := List.mem_range.mp hi
  simp [store, lt]

-- The stream is chosen independently of the load width. The delivered
-- bytes include the upper half, so an erroneous X extension is observable.
theorem transfer (m : Nat → Nat) (a split size opc : Nat) (err : Bool) (x : BitVec 64)
    (valid : 2 ≤ opc ∧ opc ≤ 3 ∧ size + opc ≤ 4) :
    (execute x (emit size opc)).bind (fun v =>
      Streams.replay 8 ⟨[],[]⟩ (send (store m a 8 v) a split err)) =
    some (if err then ⟨[], bytes (cast x size opc)⟩ else ⟨bytes (cast x size opc), []⟩) := by
  rw [signed x size opc valid, Option.bind_some, Streams.delivery _ _ _ (by simp)]
  have len : (bytes (cast x size opc)).length = 8 := by simp [bytes]
  cases err <;> simp [Streams.total, send, Streams.collect, gather, len, -List.take_range, -List.length_append]

#print axioms gather
#print axioms transfer
end Access
