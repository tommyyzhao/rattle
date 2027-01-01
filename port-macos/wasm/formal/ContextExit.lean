-- SPDX-License-Identifier: Apache-2.0
-- Returned register values are assumed to be those at the predicate.
-- Conditional branches do not write them, and retries precede writeback.
namespace ContextExit
open TraceExit

structure Context where
  regs : Nat → BitVec 64
  nzcv : Fin 16
  pages : Nat

def reg (s : Context) (r : Nat) : BitVec 64 := if r = 31 then 0 else s.regs r

def taken (s : Context) (w : Nat) : Bool :=
  if w / 2^24 = 0x54 then Conditions.holds (w%16) s.nzcv.val
  else Compare.taken (2*(w/2^31) + w/2^24%2) (w%32) s.regs

def destination (s : Context) (pc w : Nat) : Int :=
  pc + (if taken s w then Branches.displacement (w/32 : Nat) 19 else 4)

-- Relate the exit reader to evaluation of the actual Wasm predicate
-- fragments. Both equations allow an arbitrary pre-existing stack.
theorem flags (s : Context) (w : Nat) (op : w / 2^24 = 0x54) (stack : List Conditions.Slot) :
    (Conditions.code[w%16]?.bind fun cs => Conditions.run s.nzcv.val cs stack) =
      some (.bit (taken s w) :: stack) := by
  rw [taken,ite_eq_left op]
  exact Conditions.predicate ⟨w%16,by omega⟩ s.nzcv stack

theorem compare (s : Context) (w : Nat) (bound : w < 2^32)
    (op : w / 2^25 % 64 = 26) (stack : List Compare.Slot) :
    Compare.predicate w s.regs stack = some (Compare.flag (taken s w) :: stack) := by
  rw [Compare.refinement w bound,ite_eq_left op,taken,ite_eq_right (by omega)]

def width (w : Nat) := 2^(w / 2^30)
def mode (w : Nat) := if w / 2^24 % 2 = 1 then 0 else w / 2^10 % 4
def delta (w : Nat) : BitVec 64 :=
  if w / 2^24 % 2 = 1 then BitVec.ofNat 64 (w / 2^10 % 4096 * width w)
  else
    let imm : Int := Int.ofNat (w / 2^12 % 512)
    BitVec.ofInt 64 (if imm ≥ 256 then imm-512 else imm)

def retry (s : Context) (lo hi w next : Nat) : Bool :=
  let b := reg s (w/32%32)
  if w/2^24 = 0xd6 then decide (b.toNat ≠ next)
  else
    let a := (Access.step b (delta w) (mode w)).1.toNat
    decide (a < 0x400000 ∨ s.pages*65536 < a + width w ∨
      (w/2^22%4 = 0 ∧ a < hi ∧ lo < a + width w))

theorem indirect {s : Context} {lo hi w next : Nat} (op : w/2^24 = 0xd6) :
    retry s lo hi w next = true ↔ (reg s (w/32%32)).toNat ≠ next := by
  simp [retry,op]

theorem memory {s : Context} {lo hi w next : Nat} (op : w/2^24 ≠ 0xd6)
    (bounds : width w ≤ lo ∧ lo < hi ∧ hi ≤ s.pages*65536) :
    let b := reg s (w/32%32)
    let a := (Access.step b (delta w) (mode w)).1.toNat
    retry s lo hi w next = true ↔
      Access.attempt b (delta w) (mode w) s.pages (width w) = (none,b) ∨
      (w/2^22%4 = 0 ∧ ∃ p, a ≤ p ∧ p < a+width w ∧ lo ≤ p ∧ p < hi) := by
  dsimp only
  rw [← Access.overlap _ _ _ _ (by unfold width; exact Nat.two_pow_pos _) bounds.1 bounds.2.1]
  unfold retry
  simp only [op,ite_false,decide_eq_true_eq]
  unfold Access.attempt
  cases hx : Access.step (reg s (w/32%32)) (delta w) (mode w) with
  | mk a next =>
  dsimp only
  split
  · rename_i good
    unfold Access.guardOK at good
    simp [Access.hits]
    omega
  · rename_i bad
    unfold Access.guardOK at bad
    simp
    omega

def previous (rows : Rows) (spent : Nat) := rows[(spent-1)%rows.length]?.getD (0,0)

def agrees (s : Context) (rows : Rows) (spent pc : Nat) : Bool :=
  let (atPC,w) := previous rows spent
  if spent = 0 ∨ conditional w = false then true else decide (destination s atPC w = pc)

def reason (s : Context) (lo hi : Nat) (rows : Rows) (spent left pc : Nat) : Bool :=
  let r := spent % rows.length
  let (here,w) := rows[r]?.getD (0,0)
  if pc ≠ here ∨ (r = 0 ∧ left < rows.length) then true
  else retry s lo hi w (rows[r+1]?.getD (rows.headD (0,0))).1

def verify (s : Context) (lo hi : Nat) (rows : Rows) (fuel left pc : Nat) : Bool :=
  check (path rows) fuel left pc && agrees s rows (fuel-left) pc &&
    reason s lo hi rows (fuel-left) left pc

theorem run {s : Context} {rows : Rows} {lo hi fuel left pc : Nat}
    (ok : verify s lo hi rows fuel left pc) :
    Trace.Run rows.length fuel left (fuel-left) :=
  (checked (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp ok).1).1).2

theorem last {s : Context} {rows : Rows} {lo hi fuel left pc addr w : Nat}
    (ok : verify s lo hi rows fuel left pc) (positive : left < fuel)
    (atWord : previous rows (fuel-left) = (addr,w)) (cond : conditional w) :
    destination s addr w = pc := by
  have h := (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp ok).1).2
  simpa [agrees,atWord,cond,show fuel-left ≠ 0 by omega] using h

theorem transfer {s : Context} {rows : Rows} {lo hi fuel left pc addr w : Nat}
    (ok : verify s lo hi rows fuel left pc) (positive : left < fuel)
    (atWord : previous rows (fuel-left) = (addr,w)) (cond : conditional w)
    (predicted : Int) (j : Nat)
    (edge : predicted = addr + Branches.sx (w/32 : Nat) 19 * 4 ∨ predicted = addr + 4)
    (low : 0 ≤ predicted) (high : predicted < 2^32) (fit : pc < 2^64) :
    Branches.trace addr (addr + Branches.sx (w/32 : Nat) 19 * 4) predicted (taken s w) j =
      some ⟨pc,if predicted = pc then 0 else j+1⟩ := by
  have h := Branches.conditional addr (w/32 : Nat) predicted (taken s w) j edge low high
  dsimp only at h
  have dest := last ok positive atWord cond
  unfold destination at dest
  rw [dest,Int.emod_eq_of_lt (by omega) (by omega)] at h
  exact h

#print axioms flags
#print axioms compare
#print axioms indirect
#print axioms memory
#print axioms run
#print axioms last
#print axioms transfer
end ContextExit

namespace ContextExit
open TraceExit

theorem position (spent n : Nat) (positive : 0 < spent) (nonempty : 0 < n) :
    (spent-1)%n = (if spent%n = 0 then n else spent%n)-1 := by
  have lt := Nat.mod_lt (spent-1) nonempty
  have h : spent%n = ((spent-1)%n+1)%n := by
    rw [Nat.mod_add_mod,Nat.sub_add_cancel positive]
  by_cases final : (spent-1)%n+1 = n
  · rw [final,Nat.mod_self] at h
    rw [h,ite_eq_left rfl]
    omega
  · rw [Nat.mod_eq_of_lt (by omega : (spent-1)%n+1 < n)] at h
    rw [h,ite_eq_right (by omega)]
    omega

theorem required {s : Context} {rows : Rows} {lo hi fuel left pc r w : Nat}
    (ok : verify s lo hi rows fuel left pc)
    (index : (fuel-left)%rows.length = r)
    (row : rows[r]? = some (pc,w)) (entered : r ≠ 0 ∨ rows.length ≤ left) :
    retry s lo hi w (rows[r+1]?.getD (rows.headD (0,0))).1 := by
  have h := (Bool.and_eq_true_iff.mp ok).2
  have live : ¬ (r = 0 ∧ left < rows.length) := by omega
  simpa only [reason,index,row,Option.getD_some,ne_eq,not_true_eq_false,
    false_or,ite_eq_right live] using h

#print axioms position
#print axioms required
end ContextExit
