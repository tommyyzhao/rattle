-- SPDX-License-Identifier: Apache-2.0
namespace MemoryGuard
open Access

-- Start just after local.set 36 (the effective address). Check every
-- opcode through the retry block, including memory index and br depth.
abbrev Fields := Int × Option (Int × Int) × Int × Int

def rest (width : Int) (bounds : Option (Int × Int)) : List Int → Option Fields
  | 4::64::66::tail => do
    let (pc,j) ← BranchBytes.readExit tail
    return (width,bounds,pc,j)
  | _ => none

def decode : List Int → Option Fields
  | 32::36::66::128::128::128::2::84::32::36::63::0::173::66::16::134::66::w::125::86::114::xs =>
    match xs with
    | 32::36::66::ys => do
      let (hi,z) ← Branches.read ys
      let 84::32::36::66::zs := z | none
      let (low,t) ← Branches.read zs
      let 86::113::114::tail := t | none
      rest w (some (hi,low)) tail
    | _ => rest w none xs
  | _ => none

def expected (write : Bool) (w lo hi pc j : Nat) : Fields :=
  (w, if write then some (hi,↑(lo-w)) else none, pc, j)

def check (write : Bool) (w lo hi pc j : Nat) (cs : List Int) : Bool :=
  decide ((w = 1 ∨ w = 2 ∨ w = 4 ∨ w = 8) ∧ 0x400000 ≤ lo ∧ lo ≤ pc ∧
    pc+4 ≤ hi ∧ hi ≤ 2^32 ∧ j < 512 ∧ decode cs = some (expected write w lo hi pc j))

-- Interpret the unsigned i64 comparisons, memory.size, zero extension,
-- shift and subtraction. Comparisons produce canonical i32 booleans.
def evaluate (addr : Reg) (pages : BitVec 32) (fields : Fields) : Option (Int × Int) :=
  let (w,bounds,pc,j) := fields
  let limit := (pages.setWidth 64 <<< 16) - BitVec.ofInt 64 w
  let bad := decide (addr.toNat < 0x400000 ∨ limit.toNat < addr.toNat)
  let clash := match bounds with
    | none => false
    | some (hi,low) => decide (addr.toNat < (BitVec.ofInt 64 hi).toNat ∧
        (BitVec.ofInt 64 low).toNat < addr.toNat)
  if bad || clash then some (pc,j) else none

abbrev allowed (a pages w lo hi : Nat) (write : Bool) :=
  guardOK a pages w ∧ (write = true → ¬ hits a w lo hi)

instance (a w lo hi : Nat) : Decidable (hits a w lo hi) := by
  unfold hits
  infer_instance

theorem decision {write : Bool} {w lo hi pc j : Nat} {cs : List Int}
    (h : check write w lo hi pc j cs) (a : Reg) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    (decode cs).map (evaluate a pages) =
      some (if allowed a.toNat pages.toNat w lo hi write then none else some (↑pc,↑j)) := by
  classical
  simp only [check,decide_eq_true_eq] at h
  obtain ⟨hw,hl,hm,he,hh,_,eq⟩ := h
  have bound : ((pages.setWidth 64 <<< 16) - BitVec.ofInt 64 w).toNat =
      pages.toNat * 65536 - w := by
    simp [BitVec.toNat_sub,BitVec.toNat_shiftLeft,BitVec.toNat_setWidth,
      BitVec.ofInt_natCast,Nat.shiftLeft_eq]
    omega
  have high : (BitVec.ofInt 64 hi).toNat = hi := by
    simp [BitVec.ofInt_natCast,Nat.mod_eq_of_lt (show hi < 2^64 by omega)]
  have low : (BitVec.ofInt 64 (↑(lo-w) : Int)).toNat = lo-w := by
    simp [BitVec.ofInt_natCast,Nat.mod_eq_of_lt (show lo-w < 2^64 by omega)]
  cases write <;> simp [eq,expected,evaluate,allowed,guardOK,hits] <;>
    split <;> split <;> simp_all <;> omega

-- A continuing trace can narrow safely and a store preserves all
-- recorded instruction fetches, including the current instruction.
theorem proceed {write : Bool} {w lo hi pc j : Nat} {cs : List Int}
    (h : check write w lo hi pc j cs) (a : Reg) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (pass : (decode cs).map (evaluate a pages) = some none) :
    0x400000 ≤ a.toNat ∧ a.toNat+w ≤ pages.toNat*65536 ∧
    (a.setWidth 32).toNat = a.toNat ∧
    (write = true → ∀ (mem : Nat → Nat) (v p : Nat), lo ≤ p → p+4 ≤ hi →
      Boundary.fetch (store mem a.toNat w v) p = Boundary.fetch mem p) := by
  rw [decision h a pages hp] at pass
  split at pass
  · rename_i ok
    simp only [check,decide_eq_true_eq] at h
    obtain ⟨hw,hl,_,_,_,_,_⟩ := h
    obtain ⟨floor,fit,wrap⟩ := (narrow a _ w hp (by omega)).mp ok.1
    refine ⟨floor,fit,wrap,?_⟩
    intro writing m v p low high
    exact code m _ _ _ _ _ v (by omega) (by omega) ⟨low,high⟩ (ok.2 writing)
  · simp at pass

-- A retry leaves the faulting instruction uncharged. The interpreter
-- still has a unit of fuel even when the original grant was exact.
theorem handoff {write : Bool} {w lo hi pc j : Nat} {cs : List Int}
    (h : check write w lo hi pc j cs) (a : Reg) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (fail : ¬ allowed a.toNat pages.toNat w lo hi write)
    (fuel n : Nat) (entry : n ≤ fuel) (pos : j < n) :
    (decode cs).map (evaluate a pages) = some (some (↑pc,↑j)) ∧
    Trace.Run n fuel (fuel-j) j ∧ 0 < fuel-j ∧
    fuel-j-1 = fuel-Trace.cost n (.branch j) := by
  rw [decision h a pages hp,ite_eq_right fail]
  exact ⟨rfl,retry fuel n j entry pos⟩

-- vm.rs accepts addresses down to 2 MiB. A valid interpreter access
-- still retries at the JIT's higher floor or on overlap with trace code.
theorem interpreter {write : Bool} {w lo hi pc j : Nat} {cs : List Int}
    (h : check write w lo hi pc j cs) (a : Reg) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    (decode cs).map (evaluate a pages) = some (some (↑pc,↑j)) ↔
      (a.toNat < 0x200000 ∨ pages.toNat * 65536 - w < a.toNat) ∨
      (0x200000 ≤ a.toNat ∧ a.toNat < 0x400000) ∨
      (write = true ∧ ∃ p, a.toNat ≤ p ∧ p < a.toNat+w ∧ lo ≤ p ∧ p < hi) := by
  rw [decision h a pages hp]
  simp only [check,decide_eq_true_eq] at h
  obtain ⟨hw,hl,hm,he,_,_,_⟩ := h
  rw [← overlap a.toNat w lo hi (by omega) (by omega) (by omega)]
  cases write <;> simp [allowed,guardOK,hits] <;> omega

#print axioms decision
#print axioms proceed
#print axioms handoff
#print axioms interpreter
end MemoryGuard
