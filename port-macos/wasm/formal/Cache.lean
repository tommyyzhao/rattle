-- SPDX-License-Identifier: Apache-2.0
namespace TraceCache
open TraceExit
abbrev Memory := Nat → Nat

-- Immutable addresses and instruction words. There may be holes,
-- repeated addresses or backwards branches in the recorded path.
def snapshot (m : Memory) (pcs : List Nat) : Rows :=
  pcs.map fun pc => (pc,Boundary.fetch m pc)

def matchesImage (rows : Rows) (m : Memory) : Bool :=
  rows.all fun row => Boundary.fetch m row.1 == row.2

theorem words (old now : Memory) (pcs : List Nat) :
    matchesImage (snapshot old pcs) now = true ↔
      ∀ pc ∈ pcs, Boundary.fetch now pc = Boundary.fetch old pc := by
  simp [snapshot,matchesImage]

theorem bytes (old now : Memory) (pcs : List Nat)
    (a : ∀ p, old p < 256) (b : ∀ p, now p < 256) :
    matchesImage (snapshot old pcs) now = true ↔
    ∀ pc ∈ pcs, ∀ j < 4, now (pc+j) = old (pc+j) := by
  rw [words]
  constructor
  · intro h pc member j bound
    have eq := h pc member
    unfold Boundary.fetch at eq
    have a0 := a pc
    have a1 := a (pc+1)
    have a2 := a (pc+2)
    have a3 := a (pc+3)
    have b0 := b pc
    have b1 := b (pc+1)
    have b2 := b (pc+2)
    have b3 := b (pc+3)
    have z : now pc = old pc := by omega
    have o : now (pc+1) = old (pc+1) := by omega
    have t : now (pc+2) = old (pc+2) := by omega
    have u : now (pc+3) = old (pc+3) := by omega
    rcases (show j = 0 ∨ j = 1 ∨ j = 2 ∨ j = 3 by omega) with h|h|h|h <;> subst j <;> assumption
  · intro h pc member
    unfold Boundary.fetch
    have eq := h pc member
    rw [show now pc = old pc from eq 0 (by decide),eq 1 (by decide),eq 2 (by decide),eq 3 (by decide)]

theorem current (old now : Memory) (pcs : List Nat)
    (ok : matchesImage (snapshot old pcs) now) :
    snapshot now pcs = snapshot old pcs := by
  apply List.map_congr_left
  intro pc member
  simp [(words old now pcs).mp ok pc member]

theorem stable {old now later : Memory} {lo hi : Nat} {pcs : List Nat}
    (ok : matchesImage (snapshot old pcs) now)
    (cover : ∀ pc ∈ pcs, lo ≤ pc ∧ pc+4 ≤ hi)
    (writes : Address.Stores lo hi now later) :
    matchesImage (snapshot old pcs) later := by
  apply (words _ _ _).mpr
  intro pc member
  obtain ⟨low,high⟩ := cover pc member
  rw [Address.history writes pc low high]
  exact (words _ _ _).mp ok pc member

-- One returned Wasm grant. The caller observes a fresh context and
-- remaining fuel, and retains the private path across calls.
structure State where
  mem : Memory
  pc : Nat
  ctx : ContextExit.Context

abbrev Invoke := State → Nat → Nat × State

def chunks (rows : Rows) (lo hi : Nat) (invoke : Invoke) (s : State)
    (fuel : Nat) : Option (Nat × State) :=
  let cap := rows.length * 1024
  let grant := min fuel cap
  let (left,t) := invoke s grant
  if !ContextExit.verify t.ctx lo hi rows grant left t.pc then none
  else if fuel ≤ cap then some (left,t)
  else if left ≠ 0 ∨ t.pc ≠ (path rows).head then some (fuel-(cap-left),t)
  else if cap = 0 then none
  else chunks rows lo hi invoke t (fuel-cap)
termination_by fuel
decreasing_by omega

def execute (rows : Rows) (lo hi : Nat) (invoke : Invoke) (s : State) (fuel : Nat) :=
  if matchesImage rows s.mem then chunks rows lo hi invoke s fuel else some (fuel,s)

theorem checked {rows : Rows} {lo hi : Nat} {invoke : Invoke} {s t : State} {fuel left : Nat}
    (ok : chunks rows lo hi invoke s fuel = some (left,t)) :
    left ≤ fuel ∧ History (path rows) fuel left (fuel-left) := by
  induction fuel using Nat.strongRecOn generalizing s with
  | ind fuel ih =>
    rw [chunks] at ok
    dsimp only at ok
    cases step : invoke s (min fuel (rows.length * 1024)) with
    | mk rem u =>
      rw [step] at ok
      dsimp only at ok
      split at ok
      · contradiction
      · rename_i passed
        simp at passed
        have check := (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp passed).1).1
        have bounds := of_decide_eq_true check
        have size : (path rows).n = rows.length := rfl
        split at ok
        · rename_i small
          rw [Nat.min_eq_left small] at check
          cases ok
          exact ⟨by omega,.last _ _ _ check⟩
        · rename_i big
          rw [Nat.min_eq_right (by omega)] at check
          split at ok
          · rename_i out
            cases ok
            have exit := History.exit (p:=path rows) fuel rem t.pc (by omega) check out
            rw [size] at exit
            refine ⟨by omega,?_⟩
            rwa [show fuel-(fuel-(rows.length*1024-rem)) = rows.length*1024-rem by omega]
          · rename_i back
            split at ok
            · contradiction
            · have zero : rem = 0 := by omega
              have head : u.pc = (path rows).head := by simp_all
              rw [zero,head] at check
              obtain ⟨bound,rest⟩ := ih (fuel-rows.length*1024) (by omega) ok
              refine ⟨by omega,?_⟩
              rw [show fuel-left = (path rows).n*1024+(fuel-rows.length*1024-left) by omega]
              exact .more _ _ _ (by omega) check rest

theorem stale {old : Memory} {pcs : List Nat} {lo hi fuel pc j : Nat} {s : State}
    (a : ∀ p, old p < 256) (b : ∀ p, s.mem p < 256) (atPC : pc ∈ pcs)
    (off : j < 4) (change : s.mem (pc+j) ≠ old (pc+j)) (invoke : Invoke) :
    execute (snapshot old pcs) lo hi invoke s fuel = some (fuel,s) := by
  unfold execute
  split
  · rename_i ok
    exact False.elim (change ((bytes old s.mem pcs a b).mp ok pc atPC j off))
  · rfl

-- The wrapper either returns the entire input unchanged or supplies
-- a valid history over words freshly fetched from the entry memory.
theorem dispatch {old : Memory} {pcs : List Nat} {lo hi fuel left : Nat}
    {s t : State} {invoke : Invoke}
    (ok : execute (snapshot old pcs) lo hi invoke s fuel = some (left,t)) :
    (left = fuel ∧ t = s) ∨
    (left ≤ fuel ∧ History (path (snapshot s.mem pcs)) fuel left (fuel-left)) := by
  unfold execute at ok
  split at ok
  · rename_i hit
    rw [current old s.mem pcs hit]
    exact Or.inr (checked ok)
  · cases ok
    exact .inl ⟨rfl,rfl⟩

-- A cache miss, including a miss with zero charge, is followed by the
-- same remaining interpreter/trace segments in the dispatch.
theorem slice {old : Memory} {pcs : List Nat} {lo hi fuel left final spent : Nat}
    {s t : State} {invoke : Invoke}
    (ok : execute (snapshot old pcs) lo hi invoke s fuel = some (left,t))
    (tail : Dispatch.Tail left final spent) :
    Scheduler.Slice fuel final (fuel-left+spent) ∧ final + (fuel-left+spent) = fuel := by
  rcases dispatch ok with h|h
  · rw [h.1] at tail ⊢
    simp only [Nat.sub_self,Nat.zero_add]
    exact ⟨Dispatch.charges tail,Scheduler.sliceCost (Dispatch.charges tail)⟩
  · exact TraceExit.dispatch h.2 tail

#print axioms words
#print axioms bytes
#print axioms current
#print axioms stable
#print axioms checked
#print axioms stale
#print axioms dispatch
#print axioms slice
end TraceCache

namespace TraceCache

-- The guard runs once, before all chunks. Allow arbitrary data writes
-- and context changes that preserve the protected instruction range.
theorem retained {old : Memory} {pcs : List Nat} {lo hi fuel left : Nat}
    {s t : State} {invoke : Invoke}
    (cover : ∀ pc ∈ pcs, lo ≤ pc ∧ pc+4 ≤ hi)
    (writes : ∀ u n, matchesImage (snapshot old pcs) u.mem →
      n ≤ pcs.length*1024 → Address.Stores lo hi u.mem (invoke u n).2.mem)
    (hit : matchesImage (snapshot old pcs) s.mem)
    (ok : chunks (snapshot old pcs) lo hi invoke s fuel = some (left,t)) :
    matchesImage (snapshot old pcs) t.mem := by
  induction fuel using Nat.strongRecOn generalizing s with
  | ind fuel ih =>
    have law := writes s (min fuel ((snapshot old pcs).length*1024)) hit
      (by simp [snapshot]; omega)
    rw [chunks] at ok
    dsimp only at ok
    cases step : invoke s (min fuel ((snapshot old pcs).length * 1024)) with
    | mk rem u =>
      rw [step] at law ok
      have next := stable hit cover law
      dsimp only at ok
      split at ok
      · contradiction
      · split at ok
        · cases ok; exact next
        · split at ok
          · cases ok; exact next
          · split at ok
            · contradiction
            · exact ih (fuel-(snapshot old pcs).length*1024) (by omega) next ok

#print axioms retained
end TraceCache

namespace TraceCache

-- The image used at compilation and the current image may differ
-- anywhere except the recorded instruction bytes, including load data.
def consecutive (pc : Nat) : List Transfer.Fragment → List Nat
  | [] => []
  | _::fs => pc :: consecutive (pc+4) fs

theorem revalidate {old now : Memory} {lo hi pc j : Nat} {fs : List Transfer.Fragment}
    (ok : Transfer.accepted lo hi old pc j fs)
    (hit : matchesImage (snapshot old (consecutive pc fs)) now) :
    Transfer.accepted lo hi now pc j fs := by
  induction fs generalizing pc j with
  | nil => rfl
  | cons f fs ih =>
    simp only [Transfer.accepted,Bool.and_eq_true] at ok ⊢
    simp only [consecutive,snapshot,List.map_cons,matchesImage,List.all_cons,
      Bool.and_eq_true,beq_iff_eq] at hit
    rw [hit.1]
    exact ⟨ok.1, ih ok.2 hit.2⟩

theorem reload {old : Memory} {lo hi pc j : Nat} {fs : List Transfer.Fragment}
    (s : Transfer.State) (pages : BitVec 32) (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (ok : Transfer.accepted lo hi old pc j fs)
    (hit : matchesImage (snapshot old (consecutive pc fs)) s.2) :
    Transfer.jit pages s fs = some (Transfer.interpret pages lo hi s pc j fs.length) :=
  Transfer.sequence s (revalidate ok hit) pages hp

#print axioms revalidate
#print axioms reload
end TraceCache

namespace TraceCache
open Scheduler

-- Use the wrapper result directly in a cached mode-4 handoff. Even if
-- the trace is stale or retries without charge, the hot branch ran.
theorem turn {src dst : Pool} {budget grant left spent finish final rest turns : Nat}
    {old : Memory} {pcs : List Nat} {lo hi : Nat} {invoke : Invoke} {s t : State}
    (change : Step src dst) (positive : 0 < quantum src.live budget)
    (hot : suspended 4 3 (quantum src.live budget) grant)
    (ok : execute (snapshot old pcs) lo hi invoke s grant = some (left,t))
    (tail : Dispatch.Tail left finish spent)
    (next : Schedule dst (budget - (quantum src.live budget - finish)) final rest turns) :
    final + (quantum src.live budget - grant + (grant-left+spent) + rest) = budget ∧
    turns + 1 ≤ quantum src.live budget - grant + (grant-left+spent) + rest := by
  have progress := ((Scheduler.handoff _ _ _ _ positive).mpr hot).2.1
  exact shared (.dispatch src dst budget grant finish _ rest final turns change (by omega)
    (slice ok tail).1 next)

#print axioms turn
end TraceCache
