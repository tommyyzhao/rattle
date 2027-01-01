-- SPDX-License-Identifier: Apache-2.0
-- One bounded invocation of the compiled loop. Retry and branch describe
-- the recorded words at zero-based positions and their allowed exit PCs.
namespace TraceExit

structure Path where
  n : Nat
  head : Nat
  retry : Nat → Nat → Bool
  branch : Nat → Nat → Bool

-- Forward execution. Laps are charged in full before the last guard,
-- retry or branch. The branch itself executes. A retry does not.
inductive Stop (p : Path) (left pc : Nat) : Nat → Prop where
  | guard (short : left < p.n) (here : pc = p.head) : Stop p left pc 0
  | retry (j : Nat) (index : j < p.n) (fit : p.n ≤ left+j)
      (edge : p.retry j pc) : Stop p left pc j
  | branch (j : Nat) (index : j < p.n) (fit : p.n ≤ left+(j+1))
      (edge : p.branch j pc) : Stop p left pc (j+1)
  | lap (spent : Nat) (next : Stop p left pc spent) : Stop p left pc (p.n+spent)

-- Recover both candidate edges in constant time. Charge n for the last
-- branch even though its residue is zero. Distinguish it from retry 0.
def accept (p : Path) (spent left pc : Nat) : Prop :=
  let r := spent % p.n
  let c := if r = 0 then p.n else r
  (r = 0 ∧ left < p.n ∧ pc = p.head) ∨
  (p.n ≤ left+r ∧ p.retry r pc) ∨
  (c ≤ spent ∧ p.n ≤ left+c ∧ p.branch (c-1) pc)

instance (p : Path) (spent left pc : Nat) : Decidable (accept p spent left pc) := by
  unfold accept
  infer_instance

variable {p : Path} {spent left pc : Nat}

theorem complete (run : Stop p left pc spent) : accept p spent left pc := by
  induction run with
  | guard short here => exact Or.inl ⟨Nat.zero_mod _,short,here⟩
  | retry j index fit edge =>
    unfold accept
    rw [Nat.mod_eq_of_lt index]
    exact Or.inr (Or.inl ⟨fit,edge⟩)
  | branch j index fit edge =>
    have cost : (if (j+1)%p.n = 0 then p.n else (j+1)%p.n) = j+1 := by
      by_cases last : j+1 = p.n
      · simp [last]
      · rw [Nat.mod_eq_of_lt (by omega : j+1 < p.n)]
        simp
    exact Or.inr (Or.inr (by rw [cost]; exact ⟨Nat.le_refl _,fit,edge⟩))
  | lap spent _ ih =>
    unfold accept at *
    rw [Nat.add_mod_left]
    rcases ih with h | h | ⟨bound,rest⟩
    · exact Or.inl h
    · exact Or.inr (Or.inl h)
    · exact Or.inr (Or.inr ⟨Nat.le_trans bound (Nat.le_add_left _ _),rest⟩)

theorem laps (k : Nat) (last : Stop p left pc spent) : Stop p left pc (p.n*k+spent) := by
  induction k with
  | zero => simpa
  | succ k ih =>
    rw [Nat.mul_succ,Nat.add_comm (p.n*k),Nat.add_assoc]
    exact .lap _ ih

theorem sound (pos : 0 < p.n) (ok : accept p spent left pc) : Stop p left pc spent := by
  let r := spent % p.n
  let k := spent / p.n
  have lt : r < p.n := Nat.mod_lt _ pos
  have sum : p.n*k+r = spent := Nat.div_add_mod _ _
  change (r = 0 ∧ _ ∧ _) ∨ (_ ∧ p.retry r pc) ∨ _ at ok
  rcases ok with ⟨zero,short,here⟩ | ⟨fit,edge⟩ | ⟨bound,fit,edge⟩
  · rw [← sum,zero]
    exact laps k (.guard short here)
  · rw [← sum]
    exact laps k (.retry r lt fit edge)
  · by_cases zero : r = 0
    · simp only [show spent % p.n = 0 from zero,ite_true] at bound fit edge
      cases hk : k with
      | zero => simp [hk,zero] at sum; omega
      | succ i =>
        rw [hk,Nat.mul_succ,zero,Nat.add_zero] at sum
        rw [← sum]
        apply laps
        have h := Stop.branch (p:=p) (left:=left) (p.n-1) (by omega)
          (by omega) edge
        rwa [Nat.sub_add_cancel pos] at h
    · simp only [show spent % p.n ≠ 0 from zero,ite_false] at fit edge
      have h := Stop.branch (p:=p) (left:=left) (r-1) (by omega) (by change p.n ≤ left+r at fit; omega) edge
      rw [Nat.sub_add_cancel (by omega : 1 ≤ r)] at h
      rw [← sum]
      exact laps k h

theorem accounting (pos : 0 < p.n) (ok : accept p spent left pc) :
    Trace.Run p.n (left+spent) left spent := by
  have forward := sound pos ok
  clear ok
  induction forward with
  | guard short _ => exact .stop _ short
  | retry j index fit _ =>
    simpa [Trace.cost] using Trace.Run.leave (n:=p.n) (left+j) (.retry j) fit index (by simp)
  | branch j index fit _ =>
    simpa [Trace.cost] using Trace.Run.leave (n:=p.n) (left+(j+1)) (.branch j) fit index (by simp)
  | lap spent _ ih =>
    apply Trace.Run.turn _ _ _ (by omega)
    rwa [show left+(p.n+spent)-p.n = left+spent by omega]

#print axioms complete
#print axioms sound
#print axioms accounting
end TraceExit

namespace TraceExit

-- The JS check runs on each individual Wasm grant, not the global
-- budget. The subtraction and conversion to Number are always exact.
def check (p : Path) (fuel left pc : Nat) : Bool :=
  decide (0 < p.n ∧ p.n ≤ 512 ∧ fuel ≤ p.n*1024 ∧ left ≤ fuel ∧
    accept p (fuel-left) left pc)

theorem checked {p : Path} {fuel left pc : Nat} (ok : check p fuel left pc) :
    fuel-left < 2^53 ∧ Trace.Run p.n fuel left (fuel-left) := by
  obtain ⟨pos,cap,grant,limit,h⟩ := of_decide_eq_true ok
  have run := accounting pos h
  rw [Nat.add_sub_of_le limit] at run
  exact ⟨by omega,run⟩

-- The wrapper can only lend a further grant after the previous one
-- exhausted its budget and returned to the same head.
inductive History (p : Path) : Nat → Nat → Nat → Prop where
  | last (fuel left pc : Nat) (ok : check p fuel left pc) :
      History p fuel left (fuel-left)
  | exit (fuel left pc : Nat) (big : p.n*1024 < fuel)
      (ok : check p (p.n*1024) left pc) (out : left ≠ 0 ∨ pc ≠ p.head) :
      History p fuel (fuel-(p.n*1024-left)) (p.n*1024-left)
  | more (fuel left rest : Nat) (big : p.n*1024 < fuel)
      (ok : check p (p.n*1024) 0 p.head)
      (next : History p (fuel-p.n*1024) left rest) :
      History p fuel left (p.n*1024+rest)

theorem chunks {p : Path} {fuel left spent : Nat} (h : History p fuel left spent) :
    0 < p.n ∧ Trace.Chunks p.n p.head fuel left spent := by
  induction h with
  | last fuel left pc ok =>
    obtain ⟨pos,_,small,_⟩ := of_decide_eq_true ok
    exact ⟨pos,.last _ _ _ small (checked ok).2⟩
  | exit fuel left pc big ok out =>
    exact ⟨(of_decide_eq_true ok).1,.exit _ _ _ pc big (checked ok).2 out⟩
  | more fuel left rest big ok _ ih =>
    exact ⟨ih.1,.more _ _ _ _ big (checked ok).2 ih.2⟩

theorem dispatch {p : Path} {fuel left spent final rest : Nat}
    (h : History p fuel left spent) (next : Dispatch.Tail left final rest) :
    Scheduler.Slice fuel final (spent+rest) ∧ final + (spent+rest) = fuel := by
  obtain ⟨pos,run⟩ := chunks h
  have charged := Dispatch.charges (.compiled pos run next)
  exact ⟨charged,Scheduler.sliceCost charged⟩

-- The independent exit reader takes the low 19 bits after dropping
-- the register or condition field. Its accepted alternate address must
-- actually be the result of an ARM conditional transfer off the path.
def alternate (pc raw observed dest : Int) : Prop :=
  let jump := pc + Branches.displacement raw 19
  jump ≠ pc+4 ∧ (observed = jump ∨ observed = pc+4) ∧
    dest = if observed = jump then pc+4 else jump

theorem side {pc raw observed dest : Int} (j : Nat)
    (lo : 0x400000 ≤ pc) (hi : pc < 2^32)
    (valid : alternate pc raw observed dest) :
    ∃ taken, Branches.trace pc (pc + Branches.sx raw 19 * 4) observed taken j =
      some ⟨dest,j+1⟩ := by
  rw [Branches.signed raw 19 (by decide)]
  have range : -(2^20) ≤ Branches.displacement raw 19 ∧
      Branches.displacement raw 19 < 2^20 := by
    simp [Branches.displacement]
    split <;> omega
  obtain ⟨diff,recorded,out⟩ := valid
  rcases recorded with jump | fall
  · refine ⟨false,?_⟩
    rw [ite_eq_left jump] at out
    have small : (pc+4)%2^64 = pc+4 := Int.emod_eq_of_lt (by omega) (by omega)
    simp only [Branches.trace,jump,ne_eq,not_true_eq_false,false_and,ite_false,diff,
      decide_true,ite_true,Bool.not_false,small,out]
  · refine ⟨true,?_⟩
    rw [ite_eq_right (by omega)] at out
    have small : (pc+Branches.displacement raw 19)%2^64 = pc+Branches.displacement raw 19 :=
      Int.emod_eq_of_lt (by omega) (by omega)
    simp [Branches.trace,fall,diff,Ne.symm diff,out]
    exact small

#print axioms checked
#print axioms chunks
#print axioms dispatch
#print axioms side
end TraceExit

namespace TraceExit

abbrev Rows := List (Nat × Nat)

def retryWord (w : Nat) : Bool :=
  let top := w / 2^24 % 64
  let base := w / 1024 * 1024 + w%32
  decide (top = 57 ∨ (top = 56 ∧ w / 2^21 % 2 = 0) ∨
    (w ≠ 0xd63f0380 ∧ base ∈ [0xd61f0000,0xd63f0000,0xd65f0000]))

def conditional (w : Nat) : Bool :=
  decide (w / 2^24 ∈ [0x54,0x34,0x35,0xb4,0xb5])

instance (pc raw observed dest : Int) : Decidable (alternate pc raw observed dest) := by
  unfold alternate
  infer_instance

-- A row consists of the recorded PC and the word read at that PC.
-- A completed turn wraps to the first row, including one-word loops.
def path (rows : Rows) : Path :=
  let head := (rows.headD (0,0)).1
  ⟨rows.length,head,
    fun j dest => match rows[j]? with
      | some (pc,w) => retryWord w && decide (pc = dest)
      | none => false,
    fun j dest => match rows[j]? with
      | some (pc,w) => conditional w && decide (alternate pc (w/32 : Nat)
          (rows[j+1]?.getD (head,0)).1 dest)
      | none => false⟩

theorem retryPC {rows : Rows} {j dest : Nat} (ok : (path rows).retry j dest) :
    ∃ w, rows[j]? = some (dest,w) ∧ retryWord w := by
  simp only [path] at ok
  split at ok
  · rename_i pc w h
    simp at ok
    exact ⟨w,ok.2 ▸ h,ok.1⟩
  · contradiction

theorem branchPC {rows : Rows} {j dest : Nat} (ok : (path rows).branch j dest)
    (bounds : ∀ row ∈ rows, 0x400000 ≤ row.1 ∧ row.1 < 2^32) :
    ∃ pc w taken, rows[j]? = some (pc,w) ∧ conditional w ∧
      Branches.trace pc (pc + Branches.sx (w/32 : Nat) 19 * 4)
        (rows[j+1]?.getD ((path rows).head,0)).1 taken j = some ⟨dest,j+1⟩ := by
  simp only [path] at ok
  split at ok
  · rename_i pc w h
    obtain ⟨tag,edge⟩ := Bool.and_eq_true_iff.mp ok
    obtain ⟨lo,hi⟩ := bounds (pc,w) (List.mem_of_getElem? h)
    dsimp only at lo hi
    obtain ⟨taken,transfer⟩ := side j (pc:=pc) (by omega) (by omega) (of_decide_eq_true edge)
    exact ⟨pc,w,taken,h,tag,transfer⟩
  · contradiction

#print axioms retryPC
#print axioms branchPC
end TraceExit
