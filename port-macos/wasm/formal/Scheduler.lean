-- SPDX-License-Identifier: Apache-2.0
import Std

namespace Scheduler
open List

-- At a scheduling boundary the JS Set iterates in insertion order.
-- eligible tests either the wait address or expiry at a fixed clock value.
def wake (eligible : Nat → Bool) : Nat → List Nat → List Nat × List Nat
  | 0, ws => ([], ws)
  | _+1, [] => ([], [])
  | n+1, t :: ts =>
    if eligible t then
      let p := wake eligible n ts
      (t :: p.1, p.2)
    else
      let p := wake eligible (n+1) ts
      (p.1, t :: p.2)

theorem fifo (eligible : Nat → Bool) (n : Nat) (ws : List Nat) :
    (wake eligible n ws).1 = (ws.filter eligible).take n ∧
    (wake eligible n ws).2.filter eligible = (ws.filter eligible).drop n ∧
    (wake eligible n ws).2 <+ ws := by
  induction ws generalizing n with
  | nil => cases n <;> simp [wake]
  | cons t ts ih =>
    cases n with
    | zero => simp [wake]
    | succ n =>
      by_cases h : eligible t
      · obtain ⟨a,b,c⟩ := ih n
        simp [wake,h,a,b,c.cons t]
      · obtain ⟨a,b,c⟩ := ih (n+1)
        simp [wake,h,a,b,c.cons_cons t]

theorem conserved (eligible : Nat → Bool) (n : Nat) (ws : List Nat) :
    ((wake eligible n ws).1 ++ (wake eligible n ws).2).Perm ws := by
  induction ws generalizing n with
  | nil => cases n <;> simp [wake]
  | cons t ts ih =>
    cases n with
    | zero => simp [wake]
    | succ n =>
      by_cases h : eligible t
      · simpa [wake,h] using (ih n).cons t
      · simp only [wake, h, Bool.false_eq_true, ↓reduceIte]
        exact perm_middle.trans ((ih (n+1)).cons t)

-- ready and waiting exclude the currently dispatched thread. Clone adds
-- the child before requeuing its parent. Timeout moves a batch without
-- rotating a running thread. Wait and exit never requeue the caller.
structure Pool where
  ready : List Nat
  waiting : List Nat
  live : Nat
  last : Nat

def Pool.ids (s : Pool) := s.ready ++ s.waiting

def Valid (s : Pool) : Prop :=
  s.ids.Nodup ∧ s.live = s.ids.length ∧ s.live ≤ 64 ∧ ∀ t ∈ s.ids, t ≤ s.last

def transfer (s : Pool) (eligible : Nat → Bool) (n : Nat) : Pool :=
  let p := wake eligible n s.waiting
  {s with ready := s.ready ++ p.1, waiting := p.2}

theorem move (s : Pool) (ok : Valid s) (eligible : Nat → Bool) (n : Nat) :
    Valid (transfer s eligible n) ∧
    (transfer s eligible n).ready = s.ready ++ (s.waiting.filter eligible).take n := by
  have perm : (transfer s eligible n).ids.Perm s.ids := by
    simp only [Pool.ids, transfer, append_assoc]
    exact (conserved eligible n s.waiting).append_left _
  exact ⟨⟨perm.nodup_iff.mpr ok.1, ok.2.1.trans perm.length_eq.symm,
    ok.2.2.1, fun t ht => ok.2.2.2 t (perm.mem_iff.mp ht)⟩,
    by simp [transfer, (fifo eligible n s.waiting).1]⟩

#print axioms fifo
#print axioms move
end Scheduler

namespace Scheduler
open List

-- Unsuccessful clone, immediate error and gettid use the same rotation
-- as a yield. A wake performs transfer before the caller rotates.
inductive Step : Pool → Pool → Prop where
  | rotate (t rs ws live last) :
      Step ⟨t::rs, ws, live, last⟩ ⟨rs ++ [t], ws, live, last⟩
  | wait (t rs ws live last) :
      Step ⟨t::rs, ws, live, last⟩ ⟨rs, ws ++ [t], live, last⟩
  | transferBatch (s eligible n) : Step s (transfer s eligible n)
  | spawn (t rs ws live last) (room : live < 64) :
      Step ⟨t::rs, ws, live, last⟩ ⟨rs ++ [last+1,t], ws, live+1, last+1⟩
  | exit (t rs ws live last) :
      Step ⟨t::rs, ws, live, last⟩ ⟨rs, ws, live-1, last⟩

theorem reorder {a b : Pool} (ok : Valid a) (p : b.ids.Perm a.ids)
    (count : b.live = a.live) (fresh : b.last = a.last) : Valid b :=
  ⟨p.nodup_iff.mpr ok.1, count.trans (ok.2.1.trans p.length_eq.symm),
    count.symm ▸ ok.2.2.1, fun t ht => fresh.symm ▸ ok.2.2.2 t (p.mem_iff.mp ht)⟩

theorem step {a b : Pool} (ok : Valid a) (event : Step a b) : Valid b := by
  cases event with
  | transferBatch s eligible n => exact (move _ ok eligible n).1
  | rotate t rs ws live last =>
    refine reorder ok ?_ rfl rfl
    simp only [Pool.ids, append_assoc, cons_append]
    exact perm_middle
  | wait t rs ws live last =>
    refine reorder ok ?_ rfl rfl
    simp only [Pool.ids, ← append_assoc, cons_append]
    exact perm_append_comm
  | exit t rs ws live last =>
    simp only [Valid, Pool.ids, cons_append, nodup_cons, length_cons, forall_mem_cons] at *
    exact ⟨ok.1.2, by omega, by omega, ok.2.2.2.2⟩
  | spawn t rs ws live last room =>
    have p : ((rs ++ [last+1,t]) ++ ws).Perm ((last+1) :: t :: (rs ++ ws)) := by
      rw [append_assoc]
      exact perm_middle.trans (perm_middle.cons _)
    have fresh : last+1 ∉ t :: (rs ++ ws) := by
      intro h
      have : last+1 ≤ last := ok.2.2.2 _ h
      omega
    refine ⟨p.nodup_iff.mpr (nodup_cons.mpr ⟨fresh,ok.1⟩), ?_, room, ?_⟩
    · rw [Pool.ids, p.length_eq, length_cons]
      exact congrArg (·+1) ok.2.1
    · intro i h
      rcases mem_cons.mp (p.mem_iff.mp h) with rfl | inside
      · exact Nat.le_refl _
      · exact Nat.le_trans (ok.2.2.2 _ inside) (Nat.le_succ _)

inductive History : Pool → Prop where
  | start : History ⟨[1],[],1,1⟩
  | next {a b} (prior : History a) (event : Step a b) : History b

theorem reachable {s : Pool} (history : History s) :
    Valid s ∧ (s.ready = [] → (s.live > 0 ↔ s.waiting ≠ [])) := by
  have inv : Valid s := by
    induction history with
    | start => simp [Valid, Pool.ids]
    | next _ event ih => exact step ih event
  refine ⟨inv, ?_⟩
  intro empty
  rw [inv.2.1]
  simp [Pool.ids, empty, List.length_pos_iff]

#print axioms reachable
end Scheduler

namespace Scheduler

-- Both the scheduler and interpreter use unsigned counts. A quantum
-- starts with a real dispatch. Retries can cost zero inside the slice.
def quantum (live budget : Nat) :=
  if live > 1 ∧ budget > 65536 then 65536 else budget

inductive Slice : Nat → Nat → Nat → Prop where
  | done (fuel) : Slice fuel fuel 0
  | run (fuel left finish spent) (bounded : left ≤ fuel)
      (next : Slice left finish spent) : Slice fuel finish (fuel - left + spent)

theorem sliceCost {fuel left spent : Nat} (run : Slice fuel left spent) :
    left + spent = fuel := by
  induction run with
  | done => omega
  | run _ _ _ _ _ _ ih => omega

inductive Schedule : Pool → Nat → Nat → Nat → Nat → Prop where
  | stop (s fuel) : Schedule s fuel fuel 0 0
  | readyBatch (s eligible n fuel finish spent turns)
      (next : Schedule (transfer s eligible n) fuel finish spent turns) :
      Schedule s fuel finish spent turns
  | dispatch (s t budget first left spent rest finish turns)
      (event : Step s t)
      (progress : first < quantum s.live budget)
      (inside : Slice first left spent)
      (next : Schedule t (budget - (quantum s.live budget - left)) finish rest turns) :
      Schedule s budget finish (quantum s.live budget - first + spent + rest) (turns+1)

theorem shared {s : Pool} {budget left spent turns : Nat}
    (run : Schedule s budget left spent turns) :
    left + spent = budget ∧ turns ≤ spent := by
  induction run with
  | stop => simp
  | readyBatch _ _ _ _ _ _ _ _ ih => exact ih
  | dispatch s t budget first left spent rest finish turns event progress inside next ih =>
    have balance := sliceCost inside
    have bound : quantum s.live budget ≤ budget := by unfold quantum; split <;> omega
    omega

theorem preemption (live budget first left spent : Nat) (multi : 1 < live)
    (progress : first < quantum live budget) (inside : Slice first left spent) :
    0 < quantum live budget - first + spent ∧
    quantum live budget - first + spent ≤ 65536 ∧
    budget - (quantum live budget - left) < budget := by
  have balance := sliceCost inside
  unfold quantum at *
  split <;> split at progress <;> omega

-- Shape of vm.rs suspend! returns, expressed in terms of the index of
-- the current instruction. Recording can stop *before* executing it.
def suspended (mode event fuel left : Nat) : Prop :=
  (event = 1 ∧ left = 0 ∧ (mode ≠ 5 ∨ fuel ≤ 512)) ∨
  (event = 1 ∧ mode = 5 ∧ ∃ i ≤ 512, i < fuel ∧ left = fuel - i) ∨
  (event = 2 ∧ ∃ i < fuel, left = fuel - i - 1 ∧ (mode ≠ 5 ∨ i < 512)) ∨
  (event = 3 ∧ mode = 4 ∧ ∃ i < fuel, left = fuel - i - 1) ∨
  (mode = 5 ∧ ∃ i ≤ 512, 0 < i ∧ i < fuel ∧ event = i + 3 ∧ left = fuel - i)

def accepted (mode event fuel left : Nat) : Prop :=
  left ≤ fuel ∧ (left < fuel ∨ mode = 5 ∧ event = 1) ∧
  (mode ≠ 5 ∨ fuel - left ≤ 512) ∧
  ((event = 1 ∧ (mode = 5 ∨ left = 0)) ∨ event = 2 ∨
   (mode = 4 ∧ event = 3) ∨
   (mode = 5 ∧ event ≥ 4 ∧ left > 0 ∧ event = fuel - left + 3))

theorem handoff (mode event fuel left : Nat) (positive : 0 < fuel) :
    accepted mode event fuel left ↔ suspended mode event fuel left := by
  unfold accepted suspended
  constructor
  · rintro ⟨bound, charged, cap, stop | call | hot | loop⟩
    · by_cases zero : left = 0
      · left; omega
      · right; left; exact ⟨stop.1, by omega, fuel - left, by omega, by omega, by omega⟩
    · right; right; left
      exact ⟨call, fuel - left - 1, by omega, by omega, by omega⟩
    · right; right; right; left
      exact ⟨hot.2, hot.1, fuel - left - 1, by omega, by omega⟩
    · right; right; right; right
      exact ⟨loop.1, fuel - left, by omega, by omega, by omega, by omega, by omega⟩
  · rintro (stop | ⟨_, _, i, _, _, _⟩ | ⟨_, i, _, _, _⟩ |
      ⟨_, _, i, _, _⟩ | ⟨_, i, _, _, _, _⟩) <;> omega

#print axioms handoff

-- JS must read the low byte/word before rounding to an IEEE-754 number.
theorem narrow (x : BitVec 64) :
    (x.truncate 8).toNat = x.toNat % 256 ∧
    (x.truncate 32).toNat = x.toNat % 4294967296 := by
  simp

#print axioms shared
#print axioms preemption
#print axioms narrow
end Scheduler

namespace Monitor
-- One scheduled VM, no native threads. The reservation belongs to the
-- current slice. CLREX and a return from interpret both discard it.
abbrev Key := Nat × Nat
def attempt (reservation : Option Key) (addr : Key) : Option Key × Nat :=
  (none, if reservation = some addr then 0 else 1)

theorem singleUse (held : Option Key) (location next : Key) :
    ((attempt held location).2 = 0 ↔ held = some location) ∧
    attempt (attempt held location).1 next = (none,1) ∧
    attempt none location = (none,1) := by
  simp [attempt]

-- One cell, arbitrary threads. Each thread retains the value computed in
-- X1 across preemption. A store of that possibly stale value is permitted
-- only when this slice has loaded the current cell and incremented it.
abbrev Word := BitVec 64
structure State where
  cell : Word
  payload : Nat → Word
  owner : Option Nat
  commits : Nat

inductive Step : State → State → Prop where
  | loadAdd (s : State) (tid : Nat) :
      Step s {s with
        owner := some tid
        payload := fun k => if k = tid then s.cell + 1 else s.payload k}
  | clear (s : State) : Step s {s with owner := none}
  | store (s : State) (tid : Nat) :
      Step s {s with
        owner := none
        cell := if s.owner = some tid then s.payload tid else s.cell
        commits := if s.owner = some tid then s.commits+1 else s.commits}

def agrees (initial : Word) (s : State) :=
  s.cell = initial + BitVec.ofNat 64 s.commits ∧
  ∀ t, s.owner = some t → s.payload t = s.cell + 1

theorem preserve {initial : Word} {s t : State} (ok : agrees initial s)
    (event : Step s t) : agrees initial t := by
  cases event with
  | loadAdd tid => simp [agrees, ok.1]
  | clear => simp [agrees, ok.1]
  | store tid =>
    by_cases h : s.owner = some tid
    · simp [agrees, h, ok.2 tid h, ok.1, BitVec.ofNat_add, BitVec.add_assoc]
    · simp [agrees, h, ok.1]

inductive History (initial : Word) : State → Prop where
  | start (locals) : History initial ⟨initial,locals,none,0⟩
  | more {s t} (before : History initial s) (event : Step s t) : History initial t

theorem linear {initial : Word} {s : State} (history : History initial s) :
    s.cell = initial + BitVec.ofNat 64 s.commits := by
  have inv : agrees initial s := by
    induction history with
    | start => simp [agrees]
    | more _ event ih => exact preserve ih event
  exact inv.1

#print axioms singleUse
#print axioms linear
end Monitor
