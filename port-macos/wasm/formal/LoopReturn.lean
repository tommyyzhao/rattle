-- SPDX-License-Identifier: Apache-2.0
namespace LoopReturn
open Transfer MemoryLoop

def denied (pages : BitVec 32) (lo hi pc : Nat) (s : State) :=
  let w := Boundary.fetch s.2 pc
  ¬ MemoryGuard.allowed (Address.guest s.1 w).1.toNat pages.toNat (Address.width w)
    lo hi (Address.kind w == 0)

-- The retry has not modified either the base register or memory.
theorem stopped {pages : BitVec 32} {lo hi pc j count : Nat} {s t : State}
    {dest charge : Int} (stop : interpret pages lo hi s pc j count = .retry dest charge t) :
    denied pages lo hi dest.toNat t := by
  induction count generalizing pc j s with
  | zero => contradiction
  | succ count ih =>
    rw [interpret] at stop
    cases e : reference (Boundary.fetch s.2 pc) pc j s.1 s.2 lo hi pages with
    | done u =>
      rw [e] at stop
      exact ih stop
    | retry a b u =>
      rw [e] at stop
      unfold reference at e
      dsimp only at e
      split at e
      · contradiction
      · rename_i bad
        cases e
        cases stop
        exact bad

def ends (pages : BitVec 32) (pc hi count fuel : Nat) (out : Exit) : Prop :=
  let r := (fuel-out.left) % (count+1)
  out.left ≤ fuel ∧ ((r = 0 ∧ out.left < count+1 ∧ out.dest = pc) ∨
    (r < count ∧ count+1 ≤ out.left+r ∧ out.dest = pc+4*r ∧
      denied pages pc hi out.dest out.state))

theorem residue (pages : BitVec 32) (pc hi count turns rest fuel : Nat) (s : State)
    (small : rest < count+1) (budget : fuel = turns*(count+1)+rest) :
    ends pages pc hi count fuel (cold pages pc hi count turns fuel s) := by
  induction turns generalizing fuel s with
  | zero =>
    simp only [Nat.zero_mul,Nat.zero_add] at budget
    subst fuel
    simp [ends,cold,small]
  | succ k ih =>
    rw [Nat.succ_mul] at budget
    have entry : count+1 ≤ fuel := by omega
    rw [cold]
    cases eq : interpret pages pc hi s pc 0 count with
    | retry dest cost t =>
      obtain ⟨j,bound,atPC,fee⟩ := MemoryLoop.retry eq
      simp only [ends,show cost.toNat = j by omega,show fuel-(fuel-j) = j by omega,
        Nat.mod_eq_of_lt (show j < count+1 by omega)]
      exact ⟨by omega,.inr ⟨bound,by omega,by omega,stopped eq⟩⟩
    | done t =>
      have more := ih (fuel-(count+1)) t (by omega)
      let out := cold pages pc hi count k (fuel-(count+1)) t
      have h : out.left ≤ fuel-(count+1) := more.1
      change ends pages pc hi count fuel out
      unfold ends
      rw [show fuel-out.left = count+1+(fuel-(count+1)-out.left) by omega,Nat.add_mod_left]
      exact ⟨by omega,more.2⟩

#print axioms stopped
#print axioms residue
end LoopReturn

namespace LoopReturn
open Transfer MemoryLoop TraceExit
open TraceCache (snapshot consecutive)

def rows (m : Memory) (pc : Nat) (fs : Fragments) := snapshot m (sites pc fs)

theorem order (m : Memory) (pc : Nat) (fs : Fragments) :
    (rows m pc fs).length = fs.length+1 ∧
    (rows m pc fs).headD (0,0) = (pc,Boundary.fetch m pc) ∧
    ∀ r ≤ fs.length, (rows m pc fs)[r]? = some (pc+4*r,Boundary.fetch m (pc+4*r)) := by
  induction fs generalizing pc with
  | nil =>
    simp [rows,snapshot,sites,consecutive,endPC]
  | cons f fs ih =>
    have eq : rows m pc (f::fs) = (pc,Boundary.fetch m pc)::rows m (pc+4) fs := by
      simp [rows,snapshot,sites,consecutive,endPC,show pc+4*(fs.length+1) = pc+4+4*fs.length by omega]
    rw [eq,List.length_cons,List.length_cons,(ih (pc+4)).1]
    refine ⟨rfl,rfl,?_⟩
    intro r lt
    cases r with
    | zero => simp
    | succ r =>
      rw [List.getElem?_cons_succ,(ih (pc+4)).2.2 r (by omega),
        show pc+4+4*r = pc+4*(r+1) by omega]

theorem member {m : Memory} {lo hi pc j : Nat} {fs : Fragments}
    (ok : accepted lo hi m pc j fs) (r : Nat) (lt : r < fs.length) :
    Address.valid (Boundary.fetch m (pc+4*r)) := by
  induction fs generalizing r pc j with
  | nil => simp at lt
  | cons f fs ih =>
    simp only [accepted,Bool.and_eq_true] at ok
    cases r with
    | zero =>
      simp only [Transfer.check,Address.check,Bool.and_eq_true] at ok
      simpa using ok.1.1.2.1.1.1
    | succ r =>
      rw [show pc+4*(r+1) = pc+4+4*r by omega]
      exact ih ok.2 r (by simp at lt; omega)

theorem plain {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (r : Nat) (lt : r ≤ fs.length) :
    conditional (Boundary.fetch old (pc+4*r)) = false := by
  simp only [MemoryLoop.check,Bool.and_eq_true] at ok
  by_cases last : r = fs.length
  · subst r
    have edge := ok.1.1.1
    simp only [RegisterLoop.back,BranchBytes.direct,Bool.and_eq_true,decide_eq_true_eq] at edge
    unfold endPC at edge
    simp [conditional]
    omega
  · have valid := member ok.1.1.2 r (by omega)
    simp only [Address.valid,decide_eq_true_eq] at valid
    simp [conditional]
    omega

theorem agree {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (s : ContextExit.Context) (spent dest : Nat) :
    ContextExit.agrees s (rows old pc fs) spent dest := by
  obtain ⟨len,_,atRow⟩ := order old pc fs
  have lt := Nat.mod_lt (spent-1) (show 0 < fs.length+1 by omega)
  simp only [ContextExit.agrees,ContextExit.previous,len,atRow ((spent-1)%(fs.length+1)) (by omega),
    Option.getD_some,plain ok ((spent-1)%(fs.length+1)) (by omega),or_true,ite_true]

#print axioms order
#print axioms member
#print axioms plain
#print axioms agree
end LoopReturn

namespace LoopReturn
open Transfer MemoryLoop TraceExit

-- View used by the host after invoking the raw export.
def view (m : Memory) (pages : BitVec 32) : ContextExit.Context :=
  ⟨ContextFrame.word m,⟨read m (ContextFrame.base+768) 4 % 16,by omega⟩,pages.toNat⟩

theorem displacement (w : Nat) :
    ContextExit.delta w = BitVec.ofInt 64 (Address.guestDelta w) := by
  rw [← Address.displacement]
  simp only [ContextExit.delta,Address.delta,Address.scaled,ContextExit.width,Address.width,
    Address.size]
  split
  · rw [BitVec.ofInt_natCast]
  · simp only [show 2^12 = 4096 by decide,Int.ofNat_eq_natCast]
    split <;> split <;> first | rfl | omega

theorem reason {pages : BitVec 32} {pc hi addr : Nat} {t : State} {after : Memory}
    (denial : denied pages pc hi addr t)
    (xs : ∀ i < 31, ContextFrame.word after i = t.1 i)
    (valid : Address.valid (Boundary.fetch t.2 addr))
    (next : Nat) :
    ContextExit.retry (view after pages) pc hi (Boundary.fetch t.2 addr) next := by
  let w := Boundary.fetch t.2 addr
  change Address.valid w = true at valid
  simp only [Address.valid,decide_eq_true_eq] at valid
  have eq : ContextExit.reg (view after pages) (w/32%32) = Address.get t.1 (Address.base w) := by
    unfold ContextExit.reg Address.get Address.base
    split
    · rfl
    · exact xs _ (by omega)
  change ContextExit.retry (view after pages) pc hi w next = true
  rw [ContextExit.retry,eq,ite_eq_right (by omega),displacement]
  change decide (_ ∨ _ ∨ _) = true
  rw [decide_eq_true_eq]
  let a := (Address.guest t.1 w).1.toNat
  change a < 0x400000 ∨ pages.toNat*65536 < a+Address.width w ∨
    (Address.kind w = 0 ∧ a < hi ∧ pc < a+Address.width w)
  change ¬ MemoryGuard.allowed a pages.toNat (Address.width w) pc hi (Address.kind w == 0) at denial
  simp only [MemoryGuard.allowed,Access.guardOK,Access.hits,beq_iff_eq] at denial
  omega

theorem recorded {old now : Memory} {pc : Nat} {fs : Fragments}
    (hit : TraceCache.matchesImage (rows old pc fs) now) (r : Nat) (lt : r ≤ fs.length) :
    Boundary.fetch now (pc+4*r) = Boundary.fetch old (pc+4*r) := by
  have atRow := (order old pc fs).2.2 r lt
  have h := List.all_eq_true.mp hit _ (List.mem_of_getElem? atRow)
  exact beq_iff_eq.mp h

#print axioms displacement
#print axioms reason
#print axioms recorded
end LoopReturn

namespace LoopReturn
open Transfer MemoryLoop TraceExit

theorem acceptedExit {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) {pages : BitVec 32} {fuel : Nat} {out : Exit}
    (budget : fuel ≤ (fs.length+1)*1024)
    (why : ends pages pc (limit pc fs) fs.length fuel out)
    (hit : TraceCache.matchesImage (rows old pc fs) out.state.2)
    {after : Memory} (xs : ∀ i < 31, ContextFrame.word after i = out.state.1 i)
    (dest : read after (ContextFrame.base+776) 8 = out.dest % 2^64) :
    ContextExit.verify (view after pages) pc (limit pc fs) (rows old pc fs) fuel
      out.left (read after (ContextFrame.base+776) 8) := by
  obtain ⟨len,head,atRow⟩ := order old pc fs
  have cap := (layout ok 0).2.1
  have same := agree ok (view after pages) (fuel-out.left)
  simp only [MemoryLoop.check,Bool.and_eq_true] at ok
  have edge := ok.1.1.1
  simp only [RegisterLoop.back,BranchBytes.direct,Bool.and_eq_true,endPC] at edge
  have bounds := of_decide_eq_true edge.2
  let r := (fuel-out.left)%(fs.length+1)
  have atR := atRow r (Nat.le_of_lt_succ (Nat.mod_lt _ (by omega)))
  obtain ⟨le,stop⟩ := why
  have fits : out.dest < 2^64 := by
    rcases stop with h | h <;> omega
  rw [dest,Nat.mod_eq_of_lt fits]
  simp only [ContextExit.verify,same,Bool.and_true,Bool.and_eq_true,TraceExit.check,
    decide_eq_true_eq]
  refine ⟨⟨by simp [path,len],by simpa [path,len] using cap,by simpa [path,len] using budget,
    le,?_⟩,?_⟩
  · unfold accept
    simp only [path,len,head]
    rcases stop with h | ⟨idx,fit,eq,_⟩
    · exact .inl h
    · refine .inr (.inl ⟨fit,?_⟩)
      have valid := member ok.1.1.2 r idx
      simp only [Address.valid,decide_eq_true_eq] at valid
      change out.dest = pc+4*r at eq
      rw [atR]
      simp [eq,retryWord]
      omega
  · unfold ContextExit.reason
    simp only [len]
    rw [atR]
    simp only [Option.getD_some]
    rcases stop with ⟨zero,short,_⟩ | ⟨idx,_,eq,bad⟩
    · simp [zero,short]
    · split
      · rfl
      · change out.dest = pc+4*r at eq
        have valid := member ok.1.1.2 r idx
        rw [← recorded hit r (by omega),← eq] at valid ⊢
        exact reason bad xs valid _

#print axioms acceptedExit
end LoopReturn

namespace LoopReturn
open Transfer MemoryLoop ContextFrame

-- The JS wrapper receives a signed i64. Its chunk limit keeps the
-- returned value nonnegative, even for a zero-charge retry.
theorem signed (left n : Nat) (cap : n ≤ 512) (bound : left ≤ n*1024) :
    (BitVec.ofNat 64 left).toInt = (left : Int) := by
  rw [BitVec.toInt,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega)]
  split <;> omega

theorem checked {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (m : Memory) (fuel : Frame.Word)
    (budget : fuel.toNat ≤ (fs.length+1)*1024)
    (hit : TraceCache.matchesImage (rows old pc fs) m) :
    let b := start m fuel pc
    let n := fs.length+1
    let out := cold pages pc (limit pc fs) fs.length (fuel.toNat/n) fuel.toNat (bank b,m)
    let exitBank := output b out
    let after := finish out.state.2 exitBank
    Runs pc fs pages fuel (bank b,m) out ∧
    Moves suffixCode out.state.2 exitBank after exitBank ∧
    (exitBank 0).toInt = (out.left : Int) ∧
    ContextExit.verify (view after pages) pc (limit pc fs) (rows old pc fs)
      fuel.toNat out.left (Restart.load after).pc ∧
    Trace.Run n fuel.toNat out.left (fuel.toNat-out.left) := by
  intro b n out exitBank after
  have fit : pc < 2^32 := by
    have h := ok
    simp only [MemoryLoop.check,RegisterLoop.back,BranchBytes.direct,Bool.and_eq_true] at h
    have bounds := of_decide_eq_true h.1.1.1.2
    omega
  obtain ⟨_,_,_,run,cost,spill,zero,xs,_,dest,_⟩ := ContextFrame.complete ok fit pages hp m fuel hit
  let s : TraceCache.State := ⟨m,pc,⟨bank b,⟨0,by decide⟩,pages.toNat⟩⟩
  have writes := (verified ok pages hp s fuel hit 0).2.2.2.2.1
  have same := TraceCache.stable hit (cover pc fs) writes
  have stop : ends pages pc (limit pc fs) fs.length fuel.toNat out :=
    residue pages pc (limit pc fs) _ _ (fuel.toNat%n) _ _ (Nat.mod_lt _ (by omega))
      (Nat.div_add_mod' _ _).symm
  refine ⟨run,spill,?_,acceptedExit ok budget stop same xs dest,cost⟩
  change exitBank 0 = BitVec.ofNat 64 out.left at zero
  rw [zero]
  exact signed out.left n (layout ok 0).2.1 (Nat.le_trans stop.1 budget)

#print axioms signed
#print axioms checked
end LoopReturn
