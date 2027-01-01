-- SPDX-License-Identifier: Apache-2.0
namespace MemoryLoop
open Transfer
abbrev Fragments := List Fragment

def endPC (pc : Nat) (fs : Fragments) := pc + 4*fs.length
def limit (pc : Nat) (fs : Fragments) := endPC pc fs + 4

def bodies (fs : Fragments) : List Package.Bytes :=
  fs.map fun f => f.code.map Int.toNat

-- Contiguous immediate loads/stores ending in the direct B head.
-- The backedge has no independent operation bytes. The common lap
-- sequence performs the charge and returns to the Wasm loop guard.
def check (pc : Nat) (old : Memory) (fs : Fragments) (image : Package.Bytes) :=
  RegisterLoop.back pc fs.length (Boundary.fetch old (endPC pc fs)) &&
  accepted pc (limit pc fs) old pc 0 fs &&
  fs.all (fun f => f.code.all fun x => decide (0 ≤ x ∧ x < 256)) &&
  TraceModule.validate image (RegisterLoop.entry pc (fs.length+1))
    (bodies fs) (RegisterLoop.finish (fs.length+1))

theorem layout {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (lr : Int) :
    image = TraceModule.envelope (RegisterLoop.entry pc (fs.length+1) ++
      (bodies fs).flatten ++ RegisterLoop.finish (fs.length+1)) ∧
    fs.length+1 ≤ 512 ∧
    Branches.direct (endPC pc fs) (Boundary.fetch old (endPC pc fs)) pc lr false =
      some ((pc : Int),lr) := by
  simp only [check,Bool.and_eq_true] at ok
  exact ⟨TraceModule.layout ok.2,RegisterLoop.target ok.1.1.1 lr⟩

theorem join {lo hi : Nat} {a b c : Memory}
    (ab : Address.Stores lo hi a b) (bc : Address.Stores lo hi b c) :
    Address.Stores lo hi a c := by
  induction bc with
  | empty => exact ab
  | append _ h hp w pass ih => exact .append ih h hp w pass

def resultState : Result → State
  | .done t => t
  | .retry _ _ t => t

-- Exact effect of a whole body, including all successful stores before
-- a retry. The last faulting instruction contributes no write.
theorem effects {lo hi pc j : Nat} {fs : Fragments}
    (s : State) (ok : accepted lo hi s.2 pc j fs) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    Address.Stores lo hi s.2 (resultState (interpret pages lo hi s pc j fs.length)).2 := by
  induction fs generalizing s pc j with
  | nil => exact .empty _
  | cons f fs ih =>
    simp only [accepted,Bool.and_eq_true] at ok
    rw [List.length_cons,interpret]
    cases e : reference (Boundary.fetch s.2 pc) pc j s.1 s.2 lo hi pages with
    | retry dest charge t =>
      unfold reference at e
      dsimp only at e
      split at e
      · contradiction
      · cases e
        exact .empty _
    | done t =>
      have writes := preserved ok.1 s.1 s.2 pages hp e
      exact join writes (ih t (retained ok.2 writes))

-- Count whole laps available at entry. The guard refuses a partial
-- lap, while a retry spends exactly the completed prefix of its lap.
structure Exit where
  left : Nat
  dest : Nat
  state : State

abbrev Body := State → Option Result

def spins (body : Body) (pc cost : Nat) : Nat → Nat → State → Option Exit
  | 0,fuel,s => some ⟨fuel,pc,s⟩
  | k+1,fuel,s => do
    match ← body s with
    | .retry dest charge t => return ⟨fuel-charge.toNat,dest.toNat,t⟩
    | .done t => spins body pc cost k (fuel-cost) t

def cold (pages : BitVec 32) (pc hi count : Nat) : Nat → Nat → State → Exit
  | 0,fuel,s => ⟨fuel,pc,s⟩
  | k+1,fuel,s =>
    match interpret pages pc hi s pc 0 count with
    | .retry dest charge t => ⟨fuel-charge.toNat,dest.toNat,t⟩
    | .done t => cold pages pc hi count k (fuel-(count+1)) t

theorem simulate {pc hi : Nat} {fs : Fragments} (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (k fuel : Nat)
    (s : State) (ok : accepted pc hi s.2 pc 0 fs) :
    let out := cold pages pc hi fs.length k fuel s
    spins (fun t => jit pages t fs) pc (fs.length+1) k fuel s = some out ∧
      Address.Stores pc hi s.2 out.state.2 := by
  induction k generalizing fuel s with
  | zero => exact ⟨rfl,.empty _⟩
  | succ k ih =>
    dsimp only
    rw [spins,cold,sequence s ok pages hp]
    have writes := effects s ok pages hp
    cases e : interpret pages pc hi s pc 0 fs.length with
    | retry dest charge t =>
      rw [e] at writes
      exact ⟨rfl,writes⟩
    | done t =>
      rw [e] at writes
      obtain ⟨same,more⟩ := ih (fuel-(fs.length+1)) t (retained ok writes)
      exact ⟨same,join writes more⟩

#print axioms layout
#print axioms join
#print axioms effects
#print axioms simulate
end MemoryLoop

namespace MemoryLoop
open Transfer

def sites (pc : Nat) (fs : Fragments) :=
  TraceCache.consecutive pc fs ++ [endPC pc fs]

theorem cover (pc : Nat) (fs : Fragments) :
    ∀ p ∈ sites pc fs, pc ≤ p ∧ p+4 ≤ limit pc fs := by
  induction fs generalizing pc with
  | nil => simp [sites,TraceCache.consecutive,endPC,limit]
  | cons f fs ih =>
    intro p h
    have next : endPC pc (f::fs) = endPC (pc+4) fs := by
      simp only [endPC,List.length_cons]; omega
    simp only [sites,TraceCache.consecutive,next,List.cons_append,List.mem_cons] at h
    rcases h with rfl|h
    · simp only [limit,endPC,List.length_cons]; omega
    · obtain ⟨a,b⟩ := ih (pc+4) p h
      unfold limit at *
      rw [next]
      omega

def invoke (pc : Nat) (fs : Fragments) (pages : BitVec 32) : TraceCache.Invoke :=
  fun s fuel =>
    let state := (s.ctx.regs,s.mem)
    match spins (fun t => jit pages t fs) pc (fs.length+1)
        (fuel/(fs.length+1)) fuel state with
    | none => (fuel,s)
    | some out => (out.left,⟨out.state.2,out.dest,{s.ctx with regs := out.state.1}⟩)

-- Successful validation and a fresh cache hit rule out the none case
-- for every loan. The data image and page count can change between hits.
theorem loan {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (s : TraceCache.State) (fuel : Nat)
    (hit : TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) s.mem) :
    let out := cold pages pc (limit pc fs) fs.length (fuel/(fs.length+1)) fuel (s.ctx.regs,s.mem)
    invoke pc fs pages s fuel = (out.left,⟨out.state.2,out.dest,{s.ctx with regs := out.state.1}⟩) ∧
    Address.Stores pc (limit pc fs) s.mem (invoke pc fs pages s fuel).2.mem := by
  simp only [check,Bool.and_eq_true] at ok
  have fresh : TraceCache.matchesImage (TraceCache.snapshot old
      (TraceCache.consecutive pc fs)) s.mem := by
    simp only [sites,TraceCache.snapshot,List.map_append,TraceCache.matchesImage,
      List.all_append,Bool.and_eq_true] at hit
    exact hit.1
  have valid := TraceCache.revalidate ok.1.1.2 fresh
  obtain ⟨run,writes⟩ := simulate pages hp (fuel/(fs.length+1)) fuel (s.ctx.regs,s.mem) valid
  unfold invoke
  dsimp only
  rw [run]
  exact ⟨rfl,writes⟩

-- Every successful chunk returns to the same code image, without
-- requiring a premise about the memory effect of an opaque invocation.
theorem cached {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    {s t : TraceCache.State} {fuel left : Nat}
    (hit : TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) s.mem)
    (run : TraceCache.execute (TraceCache.snapshot old (sites pc fs)) pc (limit pc fs)
      (invoke pc fs pages) s fuel = some (left,t)) :
    TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) t.mem ∧
    left ≤ fuel ∧ TraceExit.History (TraceExit.path (TraceCache.snapshot old (sites pc fs)))
      fuel left (fuel-left) := by
  rw [TraceCache.execute,ite_eq_left hit] at run
  exact ⟨TraceCache.retained (cover pc fs) (fun u n fresh _ => (loan ok pages hp u n fresh).2)
    hit run, TraceCache.checked run⟩

#print axioms cover
#print axioms loan
#print axioms cached
end MemoryLoop

namespace MemoryLoop
open Transfer

-- A retry occurs at a body instruction, never at the final backedge.
-- Both PC and charge identify that same instruction.
theorem retry {pages : BitVec 32} {lo hi pc j count : Nat} {s t : State}
    {dest charge : Int}
    (stop : interpret pages lo hi s pc j count = .retry dest charge t) :
    ∃ k < count, dest = ↑(pc + 4*k) ∧ charge = ↑(j+k) := by
  induction count generalizing pc j s with
  | zero => contradiction
  | succ count ih =>
    rw [interpret] at stop
    cases eq : reference (Boundary.fetch s.2 pc) pc j s.1 s.2 lo hi pages with
    | done u =>
      rw [eq] at stop
      obtain ⟨k,lt,p,q⟩ := ih stop
      exact ⟨k+1,by omega,by omega,by omega⟩
    | retry a b u =>
      rw [eq] at stop
      unfold reference at eq
      dsimp only at eq
      split at eq
      · contradiction
      · cases eq
        cases stop
        exact ⟨0,by omega,by simp,by simp⟩

theorem charge (pages : BitVec 32) (pc hi count turns rest fuel : Nat) (s : State)
    (small : rest < count+1) (budget : fuel = turns*(count+1)+rest) :
    let out := cold pages pc hi count turns fuel s
    Trace.Run (count+1) fuel out.left (fuel-out.left) := by
  induction turns generalizing fuel s with
  | zero =>
    simp only [Nat.zero_mul,Nat.zero_add] at budget
    subst fuel
    simpa [cold] using Trace.Run.stop (n:=count+1) rest small
  | succ k ih =>
    rw [Nat.succ_mul] at budget
    have entry : count+1 ≤ fuel := by omega
    dsimp only
    rw [cold]
    cases eq : interpret pages pc hi s pc 0 count with
    | retry dest cost t =>
      obtain ⟨j,bound,_,fee⟩ := retry eq
      have paid : cost.toNat = j := by omega
      dsimp only
      rw [paid,show fuel-(fuel-j) = j by omega]
      exact Trace.Run.leave fuel (.retry j) entry (show j < count+1 by omega) (by simp)
    | done t =>
      have more := ih (fuel-(count+1)) t (by omega)
      have balance := Trace.balance (by omega) more
      let left := (cold pages pc hi count k (fuel-(count+1)) t).left
      change left + _ = _ at balance
      change Trace.Run (count+1) fuel left (fuel-left)
      rw [show fuel-left = count+1+(fuel-(count+1)-left) by omega]
      exact .turn _ _ _ entry more

theorem accounting {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (s : TraceCache.State) (fuel : Nat)
    (hit : TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) s.mem) :
    let left := (invoke pc fs pages s fuel).1
    Trace.Run (fs.length+1) fuel left (fuel-left) := by
  rw [(loan ok pages hp s fuel hit).1]
  exact charge pages pc (limit pc fs) _ _ (fuel%(fs.length+1)) _ _
    (Nat.mod_lt _ (by omega)) (Nat.div_add_mod' _ _).symm

#print axioms retry
#print axioms charge
#print axioms accounting
end MemoryLoop

namespace MemoryLoop
open Transfer BranchBytes

-- Execute the encoded guard and lap charge on i64 values. The retry
-- path performs its own subtraction and bypasses the lap charge.
inductive Runs (pc : Nat) (fs : Fragments) (pages : BitVec 32) :
    BitVec 64 → State → Exit → Prop where
  | short {fuel s}
      (guard : readGuard fuel (guardBytes (fs.length+1)) = some true) :
      Runs pc fs pages fuel s ⟨fuel.toNat,pc,s⟩
  | retry {fuel s t dest charge}
      (guard : readGuard fuel (guardBytes (fs.length+1)) = some false)
      (run : jit pages s fs = some (.retry dest charge t)) :
      Runs pc fs pages fuel s ⟨(fuel - BitVec.ofInt 64 charge).toNat,dest.toNat,t⟩
  | lap {fuel s t next out}
      (guard : readGuard fuel (guardBytes (fs.length+1)) = some false)
      (run : jit pages s fs = some (.done t))
      (cost : readLap fuel (lapBytes (fs.length+1)) = some next)
      (more : Runs pc fs pages next t out) :
      Runs pc fs pages fuel s out

theorem execution {pc hi : Nat} {fs : Fragments}
    (cap : fs.length+1 ≤ 512)
    (pages : BitVec 32) (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (k rest : Nat) (small : rest < fs.length+1)
    (fuel : BitVec 64) (budget : fuel.toNat = k*(fs.length+1)+rest)
    (s : State) (ok : accepted pc hi s.2 pc 0 fs) :
    Runs pc fs pages fuel s (cold pages pc hi fs.length k fuel.toNat s) := by
  induction k generalizing s fuel with
  | zero =>
    simp only [Nat.zero_mul,Nat.zero_add] at budget
    exact .short ((guardAndLap (by omega) cap fuel).1.trans (by simp [budget,small]))
  | succ k ih =>
    rw [Nat.succ_mul] at budget
    have enough : fs.length+1 ≤ fuel.toNat := by omega
    obtain ⟨guard,lap⟩ := guardAndLap (by omega) cap fuel
    have enter : readGuard fuel (guardBytes (fs.length+1)) = some false :=
      guard.trans (by simp [Nat.not_lt_of_le enough])
    have run := sequence s ok pages hp
    rw [cold]
    cases eq : interpret pages pc hi s pc 0 fs.length with
    | retry dest cost t =>
      rw [eq] at run
      obtain ⟨j,bound,_,fee⟩ := retry eq
      have sub := Trace.exact_sub (fs.length+1) fuel (.retry j) (by omega)
        (show j < fs.length+1 by omega) enough
      simp only [Trace.cost] at sub
      have exactFee : (fuel - BitVec.ofInt 64 cost).toNat = fuel.toNat - cost.toNat := by
        rw [fee,Nat.zero_add,BitVec.ofInt_natCast,Int.toNat_natCast]
        omega
      dsimp only
      rw [← exactFee]
      exact .retry enter run
    | done t =>
      rw [eq] at run
      have stores := effects s ok pages hp
      rw [eq] at stores
      obtain ⟨next,chargeOK,balance⟩ := lap enter
      rw [show fuel.toNat-(fs.length+1) = next.toNat by omega]
      exact .lap enter run chargeOK (ih next (by omega) t (retained ok stores))

#print axioms execution
end MemoryLoop

namespace MemoryLoop
open Transfer

-- Bind the raw module, guest backedge, charged execution, returned
-- state and guarded writes for a fresh invocation of a cached trace.
theorem verified {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (s : TraceCache.State) (fuel : BitVec 64)
    (hit : TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) s.mem) (lr : Int) :
    let out := cold pages pc (limit pc fs) fs.length (fuel.toNat/(fs.length+1))
      fuel.toNat (s.ctx.regs,s.mem)
    image = TraceModule.envelope (RegisterLoop.entry pc (fs.length+1) ++
      (bodies fs).flatten ++ RegisterLoop.finish (fs.length+1)) ∧
    Branches.direct (endPC pc fs) (Boundary.fetch s.mem (endPC pc fs)) pc lr false =
      some ((pc : Int),lr) ∧
    Runs pc fs pages fuel (s.ctx.regs,s.mem) out ∧
    invoke pc fs pages s fuel.toNat =
      (out.left,⟨out.state.2,out.dest,{s.ctx with regs := out.state.1}⟩) ∧
    Address.Stores pc (limit pc fs) s.mem out.state.2 ∧
    Trace.Run (fs.length+1) fuel.toNat out.left (fuel.toNat-out.left) := by
  obtain ⟨bytes,cap,edge⟩ := layout ok lr
  obtain ⟨eq,writes⟩ := loan ok pages hp s fuel.toNat hit
  have cost := accounting ok pages hp s fuel.toNat hit
  rw [eq] at writes cost
  have same := (TraceCache.words _ _ _).mp hit (endPC pc fs) (by simp [sites])
  simp only [check,Bool.and_eq_true] at ok
  simp only [sites,TraceCache.snapshot,List.map_append,TraceCache.matchesImage,
    List.all_append,Bool.and_eq_true] at hit
  rw [same]
  exact ⟨bytes,edge,execution cap pages hp _ (fuel.toNat%(fs.length+1))
    (Nat.mod_lt _ (by omega)) fuel (Nat.div_add_mod' _ _).symm _
    (TraceCache.revalidate ok.1.1.2 hit.1),eq,writes,cost⟩

#print axioms verified
end MemoryLoop
