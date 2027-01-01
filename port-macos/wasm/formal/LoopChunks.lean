-- SPDX-License-Identifier: Apache-2.0
namespace LoopChunks
open Transfer MemoryLoop ContextFrame LoopReturn

def invoke (pc : Nat) (fs : Fragments) (pages : BitVec 32) : TraceCache.Invoke :=
  fun s grant =>
    let b := start s.mem (BitVec.ofNat 64 grant) pc
    let out := cold pages pc (limit pc fs) fs.length (grant/(fs.length+1)) grant (bank b,s.mem)
    let after := finish out.state.2 (output b out)
    (out.left,⟨after,(Restart.load after).pc,view after pages⟩)

theorem stable {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) {m : Memory}
    (hit : TraceCache.matchesImage (rows old pc fs) m) (b : Frame.Bank) :
    TraceCache.matchesImage (rows old pc fs) (finish m b) := by
  have h := ok
  simp only [MemoryLoop.check,RegisterLoop.back,Bool.and_eq_true] at h
  have low := (of_decide_eq_true h.1.1.1.1).1
  apply (TraceCache.words _ _ _).mpr
  intro addr site
  have bound := (cover pc fs addr site).1
  have same (p : Nat) (range : addr ≤ p) : finish m b p = m p :=
    preserved m b p (by unfold base; omega) (by unfold base; omega) (by unfold base; omega)
  rw [← (TraceCache.words _ _ _).mp hit addr site]
  unfold Boundary.fetch
  rw [same addr (by omega),same (addr+1) (by omega),same (addr+2) (by omega),
      same (addr+3) (by omega)]

theorem step {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (s : TraceCache.State) (grant : Nat)
    (cap : grant ≤ (rows old pc fs).length*1024)
    (hit : TraceCache.matchesImage (rows old pc fs) s.mem) :
    let (left,t) := invoke pc fs pages s grant
    ContextExit.verify t.ctx pc (limit pc fs) (rows old pc fs) grant left t.pc ∧
    TraceCache.matchesImage (rows old pc fs) t.mem := by
  rw [(order old pc fs).1] at cap
  have size := (layout ok 0).2.1
  let fuel := BitVec.ofNat 64 grant
  have exactGrant : fuel.toNat = grant := by
    rw [BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega)]
  have pass := (LoopReturn.checked ok pages hp s.mem fuel (by omega) hit).2.2.2.1
  let b := start s.mem fuel pc
  let u : TraceCache.State := ⟨s.mem,pc,⟨bank b,⟨0,by decide⟩,pages.toNat⟩⟩
  have writes := (verified ok pages hp u fuel hit 0).2.2.2.2.1
  rw [exactGrant] at pass writes
  exact ⟨pass,stable ok (TraceCache.stable hit (cover pc fs) writes) _⟩

#print axioms stable
#print axioms step
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop LoopReturn

theorem total {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (s : TraceCache.State) (fuel : Nat)
    (hit : TraceCache.matchesImage (rows old pc fs) s.mem) :
    ∃ left t, TraceCache.chunks (rows old pc fs) pc (limit pc fs)
      (LoopChunks.invoke pc fs pages) s fuel = some (left,t) ∧
      TraceCache.matchesImage (rows old pc fs) t.mem := by
  induction fuel using Nat.strongRecOn generalizing s with
  | ind fuel ih =>
    let cap := (rows old pc fs).length * 1024
    have pos : 0 < cap := by simp [cap,(order old pc fs).1]
    have good := step ok pages hp s (min fuel cap) (Nat.min_le_right _ _) hit
    rw [TraceCache.chunks]
    dsimp only
    cases call : LoopChunks.invoke pc fs pages s (min fuel cap) with
    | mk left t =>
      rw [call] at good
      obtain ⟨pass,same⟩ := good
      simp only [← show cap = (rows old pc fs).length*1024 from rfl,pass,
        Bool.not_true,Bool.false_eq_true,ite_false]
      split
      · exact ⟨_,_,rfl,same⟩
      · split
        · exact ⟨_,_,rfl,same⟩
        · rw [ite_eq_right (by omega)]
          exact ih (fuel-cap) (by omega) t same

#print axioms total
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop LoopReturn

-- A stale path skips the export. A hit yields a checked history even
-- though the wrapper only compares guest words at the first entry.
theorem execute {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (s : TraceCache.State) (fuel : Nat) :
    let saved := rows old pc fs
    ∃ left t, TraceCache.execute saved pc (limit pc fs)
      (LoopChunks.invoke pc fs pages) s fuel = some (left,t) ∧
      left ≤ fuel ∧
      if TraceCache.matchesImage saved s.mem then
        TraceCache.matchesImage saved t.mem ∧ TraceExit.History (TraceExit.path saved)
          fuel left (fuel-left)
      else left = fuel ∧ t = s := by
  intro saved
  unfold TraceCache.execute
  by_cases hit : TraceCache.matchesImage saved s.mem
  · obtain ⟨left,t,run,keep⟩ := total ok pages hp s fuel hit
    obtain ⟨bound,history⟩ := TraceCache.checked run
    exact ⟨left,t,by rw [ite_eq_left hit]; exact run,bound,by rw [ite_eq_left hit]; exact ⟨keep,history⟩⟩
  · exact ⟨fuel,s,by rw [ite_eq_right hit],Nat.le_refl _,by rw [ite_eq_right hit]; exact ⟨rfl,rfl⟩⟩

#print axioms execute
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop

-- Private context bytes can change between grants. Neither a guest
-- fetch nor a successful data access may observe them.
def bytes (m t : Memory) := ∀ p, 0x400000 ≤ p → m p = t p
def regs (a b : Frame.Bank) := ∀ i < 31, a i = b i
def same (s t : State) := regs s.1 t.1 ∧ bytes s.2 t.2

def paired : Result → Result → Prop
  | .done a, .done b => same a b
  | .retry p c a, .retry q d b => p = q ∧ c = d ∧ same a b
  | _, _ => False

theorem readSame {m t : Memory} (eq : bytes m t) (p n : Nat) (low : 0x400000 ≤ p) :
    read m p n = read t p n := by
  induction n generalizing p with
  | zero => rfl
  | succ n ih => rw [Transfer.read,Transfer.read,eq p low,ih _ (by omega)]

theorem getSame {a b : Frame.Bank} (eq : regs a b) (i : Nat) (bound : i ≤ 31) :
    Address.get a i = Address.get b i := by
  unfold Address.get
  split
  · rfl
  · exact eq i (by omega)

theorem changeSame {a b : Frame.Bank} (eq : regs a b) (i : Nat) (v : Frame.Word) :
    regs (Address.change a i v) (Address.change b i v) := by
  intro j lt
  simp only [Address.change,eq j lt]

theorem effectSame {a b : Frame.Bank} {m t : Memory} (h : regs a b) (e : bytes m t)
    (addr op size d : Nat) (low : 0x400000 ≤ addr) (bound : d ≤ 31) :
    same (guestEffect a m addr op size d) (guestEffect b t addr op size d) := by
  unfold guestEffect
  split
  · rw [getSame h d bound]
    refine ⟨h,?_⟩
    intro p high
    simp only [Access.store,e p high]
  · rw [readSame e addr _ low]
    refine ⟨?_,e⟩
    dsimp only
    unfold put
    split
    · exact h
    · exact changeSame h _ _

theorem pairStep {s t : State} (e : same s t) (i pc j lo hi : Nat) (pages : BitVec 32) :
    paired (reference i pc j s.1 s.2 lo hi pages) (reference i pc j t.1 t.2 lo hi pages) := by
  have addr : Address.guest s.1 i = Address.guest t.1 i := by
    unfold Address.guest
    rw [getSame e.1 _ (by unfold Address.base; omega)]
  have next : regs (Address.next s.1 i) (Address.next t.1 i) := by
    unfold Address.next
    rw [addr]
    split
    · exact changeSame e.1 _ _
    · exact e.1
  unfold reference
  rw [addr]
  dsimp only
  split
  · rename_i allowed
    have safe := allowed.1
    unfold Access.guardOK at safe
    exact effectSame next e.2 _ _ _ _ (by omega) (by omega)
  · exact ⟨rfl,rfl,e⟩

theorem pairRun {s t : State} (e : same s t) (pc j lo hi count : Nat) (pages : BitVec 32)
    (low : 0x400000 ≤ pc) :
    paired (interpret pages lo hi s pc j count) (interpret pages lo hi t pc j count) := by
  induction count generalizing s t pc j with
  | zero => exact e
  | succ n ih =>
    have fetch : Boundary.fetch s.2 pc = Boundary.fetch t.2 pc := by
      unfold Boundary.fetch
      rw [e.2 _ low,e.2 (pc+1) (by omega),e.2 (pc+2) (by omega),e.2 (pc+3) (by omega)]
    rw [interpret,interpret,fetch]
    have step := pairStep e (Boundary.fetch t.2 pc) pc j lo hi pages
    cases a : reference (Boundary.fetch t.2 pc) pc j s.1 s.2 lo hi pages <;>
      cases b : reference (Boundary.fetch t.2 pc) pc j t.1 t.2 lo hi pages <;>
      rw [a,b] at step
    · exact ih step _ _ (by omega)
    · exact False.elim step
    · exact False.elim step
    · exact step

#print axioms readSame
#print axioms getSame
#print axioms changeSame
#print axioms effectSame
#print axioms pairStep
#print axioms pairRun
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop ContextFrame LoopReturn

def equalExit (a b : Exit) := a.left = b.left ∧ a.dest = b.dest ∧ same a.state b.state

theorem pairCold {s t : State} (e : same s t) (pc hi count turns fuel : Nat)
    (pages : BitVec 32) (low : 0x400000 ≤ pc) :
    equalExit (cold pages pc hi count turns fuel s) (cold pages pc hi count turns fuel t) := by
  induction turns generalizing fuel s t with
  | zero => exact ⟨rfl,rfl,e⟩
  | succ k ih =>
    rw [cold,cold]
    have run := pairRun e pc 0 pc hi count pages low
    cases a : interpret pages pc hi s pc 0 count <;>
      cases b : interpret pages pc hi t pc 0 count <;> rw [a,b] at run
    · exact ih run _
    · exact False.elim run
    · exact False.elim run
    · obtain ⟨rfl,rfl,eq⟩ := run
      exact ⟨rfl,rfl,eq⟩

-- Cutting a run at any whole number of laps leaves either a retry
-- with positive balance or an exhausted chunk exactly at the head.
theorem cut (pages : BitVec 32) (pc hi count k more rest : Nat) (s : State) :
    let first := cold pages pc hi count k (k*(count+1)) s
    let whole := cold pages pc hi count (k+more) (k*(count+1)+rest) s
    (first.left = 0 → first.dest = pc ∧ whole = cold pages pc hi count more rest first.state) ∧
    (first.left ≠ 0 → whole = {first with left := first.left + rest}) := by
  induction k generalizing s with
  | zero => simp [cold]
  | succ k ih =>
    rw [Nat.succ_mul,Nat.succ_add]
    dsimp only
    rw [cold,cold]
    cases e : interpret pages pc hi s pc 0 count with
    | done t =>
      rw [Nat.add_sub_cancel,show k*(count+1)+(count+1)+rest-(count+1) = k*(count+1)+rest by omega]
      exact ih t
    | retry dest charge t =>
      obtain ⟨j,lt,_,fee⟩ := MemoryLoop.retry e
      dsimp only
      exact ⟨by intro; omega,fun _ => by congr 1; omega⟩

def guest (m : Memory) : State := (fun i => if i < 31 then word m i else 0,m)

theorem reloadGuest (m : Memory) (fuel : Frame.Word) (pc : Nat) :
    bank (start m fuel pc) = (guest m).1 := by
  funext i
  simp only [bank,guest]
  split
  · rename_i lt
    exact (locals m fuel pc).2.1 _ lt
  · rfl

theorem spillGuest (b : Frame.Bank) (x : Exit) :
    let m := finish x.state.2 (output b x)
    same (guest m) x.state ∧ (Restart.load m).pc = x.dest % 2^64 := by
  obtain ⟨xs,_,dest⟩ := reload x.state.2 (output b x)
  refine ⟨⟨?_,?_⟩,dest⟩
  · intro i lt
    simp [guest,lt,xs i lt,output,show i+1 ≠ 32 by omega,show i+1 ≠ 37 by omega]
  · intro p low
    exact preserved _ _ _ (by unfold base; omega) (by unfold base; omega) (by unfold base; omega)

#print axioms pairCold
#print axioms cut
#print axioms reloadGuest
#print axioms spillGuest
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop ContextFrame LoopReturn

def model (pc : Nat) (fs : Fragments) (pages : BitVec 32) (m : Memory) (fuel : Nat) :=
  cold pages pc (limit pc fs) fs.length (fuel/(fs.length+1)) fuel (guest m)

def agrees (left : Nat) (t : TraceCache.State) (x : Exit) :=
  left = x.left ∧ t.pc = x.dest ∧ same (guest t.mem) x.state

theorem grant {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32) (s : TraceCache.State)
    (fuel : Nat) :
    let (left,t) := LoopChunks.invoke pc fs pages s fuel
    agrees left t (model pc fs pages s.mem fuel) := by
  let x := model pc fs pages s.mem fuel
  have stop : ends pages pc (limit pc fs) fs.length fuel x :=
    residue pages pc (limit pc fs) _ _ (fuel%(fs.length+1)) _ _ (Nat.mod_lt _ (by omega))
      (Nat.div_add_mod' _ _).symm
  simp only [MemoryLoop.check,RegisterLoop.back,BranchBytes.direct,Bool.and_eq_true,endPC] at ok
  have bounds := of_decide_eq_true ok.1.1.1.2
  have fits : x.dest < 2^64 := by
    rcases stop.2 with h | h <;> omega
  obtain ⟨eq,dest⟩ := spillGuest (start s.mem (BitVec.ofNat 64 fuel) pc) x
  rw [Nat.mod_eq_of_lt fits] at dest
  unfold LoopChunks.invoke
  simp only [reloadGuest]
  exact ⟨rfl,dest,eq⟩

theorem splitRun (pc : Nat) (fs : Fragments) (pages : BitVec 32) (m : Memory)
    (fuel : Nat) (big : (fs.length+1)*1024 < fuel) :
    let cap := (fs.length+1)*1024
    let first := model pc fs pages m cap
    let whole := model pc fs pages m fuel
    (first.left = 0 → first.dest = pc ∧ whole =
      cold pages pc (limit pc fs) fs.length ((fuel-cap)/(fs.length+1)) (fuel-cap) first.state) ∧
    (first.left ≠ 0 → whole = {first with left := first.left + (fuel-cap)}) := by
  let n := fs.length+1
  have pos : 0 < n := by omega
  have eq := cut pages pc (limit pc fs) fs.length 1024 ((fuel-n*1024)/n) (fuel-n*1024) (guest m)
  have fuelEq : 1024*n+(fuel-n*1024) = fuel := by omega
  have turns : fuel/n = 1024+(fuel-n*1024)/n := by
    calc
      fuel/n = (1024*n+(fuel-n*1024))/n := by rw [fuelEq]
      _ = _ := by rw [Nat.mul_comm 1024 n,Nat.mul_add_div pos]
  unfold model
  dsimp only
  rw [Nat.mul_div_cancel_left _ pos,turns]
  rw [fuelEq,Nat.mul_comm 1024 n] at eq
  exact eq

#print axioms grant
#print axioms splitRun
end LoopChunks

namespace LoopChunks
open Transfer MemoryLoop LoopReturn

-- One uninterrupted interpreter execution and the wrapper agree on
-- fuel, PC, X0-X30, and every byte at or above the guest memory base.
theorem refinement {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : MemoryLoop.check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (s : TraceCache.State) (fuel : Nat)
    (hit : TraceCache.matchesImage (rows old pc fs) s.mem) :
    ∃ left t, TraceCache.execute (rows old pc fs) pc (limit pc fs)
      (LoopChunks.invoke pc fs pages) s fuel = some (left,t) ∧
      agrees left t (model pc fs pages s.mem fuel) ∧
      TraceCache.matchesImage (rows old pc fs) t.mem ∧
      TraceExit.History (TraceExit.path (rows old pc fs)) fuel left (fuel-left) := by
  obtain ⟨left,t,run,le,rest⟩ := execute ok pages hp s fuel
  rw [ite_eq_left hit] at rest
  refine ⟨left,t,run,?_,rest⟩
  rw [TraceCache.execute,ite_eq_left hit] at run
  clear rest le
  induction fuel using Nat.strongRecOn generalizing s with
  | ind fuel ih =>
    have h := ok
    simp only [MemoryLoop.check,RegisterLoop.back,Bool.and_eq_true] at h
    have low := (of_decide_eq_true h.1.1.1.1).1
    let cap := (fs.length+1)*1024
    have size := (order old pc fs).1
    rw [TraceCache.chunks] at run
    dsimp only at run
    rw [size] at run
    have current := grant ok pages s (min fuel cap)
    have fresh := step ok pages hp s (min fuel cap) (by rw [size]; exact Nat.min_le_right _ _) hit
    cases call : LoopChunks.invoke pc fs pages s (min fuel cap) with
    | mk rem u =>
      rw [call] at current fresh run
      dsimp only at current fresh run
      split at run
      · contradiction
      split at run
      · rename_i small
        rw [Nat.min_eq_left small] at current
        cases run
        exact current
      · rename_i large
        have big : cap < fuel := by omega
        rw [Nat.min_eq_right (Nat.le_of_lt big)] at current
        obtain ⟨balance,dest,eq⟩ := current
        obtain ⟨full,early⟩ := splitRun pc fs pages s.mem fuel big
        have head : (TraceExit.path (rows old pc fs)).head = pc := by
          simp only [TraceExit.path,(order old pc fs).2.1]
        rw [head] at run
        split at run
        · rename_i stopped
          have nonzero : (model pc fs pages s.mem cap).left ≠ 0 := by
            intro zero
            have samePC : (model pc fs pages s.mem cap).dest = pc := (full zero).1
            omega
          have bound : rem ≤ cap := by
            have limit := of_decide_eq_true (Bool.and_eq_true_iff.mp
              (Bool.and_eq_true_iff.mp fresh.1).1).1
            omega
          cases run
          rw [early nonzero]
          exact ⟨by dsimp only; unfold cap at *; omega,dest,eq⟩
        · rename_i more
          split at run
          · contradiction
          have zero : (model pc fs pages s.mem cap).left = 0 := by omega
          rw [(full zero).2]
          obtain ⟨fee,pcEq,result⟩ := ih (fuel-cap) (by omega) u fresh.2 run
          have continuation := pairCold eq pc (limit pc fs) fs.length
            ((fuel-cap)/(fs.length+1)) (fuel-cap) pages low
          obtain ⟨fee',pcEq',regsEq,bytesEq⟩ := continuation
          exact ⟨fee.trans fee',pcEq.trans pcEq',
            fun i lt => (result.1 i lt).trans (regsEq i lt),
            fun p high => (result.2 p high).trans (bytesEq p high)⟩

#print axioms refinement
end LoopChunks
