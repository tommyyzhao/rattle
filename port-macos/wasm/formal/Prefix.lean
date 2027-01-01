-- SPDX-License-Identifier: Apache-2.0
namespace PrefixGuard

-- Numeric host arguments after conversion. source marks a path lookup
-- in /src, clean the host table/output checks just before that lookup.
structure Call where
  number : Nat
  fd : Nat
  flags : Nat
  source : Bool
  clean : Bool

def allows (n a c : Nat) : Bool :=
  if [0,3,5,17,19].contains n then decide (3 ≤ a)
  else if n = 257 then (c &&& 579) == 0
  else [9,11,13,14,24,25,28,39,79,97,99,186,202,262,332].contains n

def stable (e : Call) := allows e.number e.fd e.flags && !e.source

def pending (e : Call) :=
  allows e.number e.fd e.flags && e.source && e.clean && Restart.eligible e.number

theorem noInput (n a c : Nat) (read : n = 0 ∨ n = 17 ∨ n = 19)
    (standard : a < 3) : allows n a c = false := by
  rcases read with h|h|h <;> subst n <;> simp [allows,Nat.not_le_of_lt standard]

theorem noClock (a c : Nat) : allows 228 a c = false := by
  rfl

theorem readOnly (a c : Nat) :
    allows 257 a c = true ↔ c &&& 579 = 0 := by
  simp [allows]

-- A step includes guest execution up to the next syscall. Only the
-- immutable kit and deterministic services are available to fixed.
-- All other calls can observe the current world, including time, stdin
-- and arbitrary changes in the source tree.
variable {S World : Type}
structure Host (S World : Type) where
  event : S → Call
  fixed : S → S
  external : World → S → S
  snapshot : S → Checkpoint.State

def step (m : Host S World) (w : World) (s : S) :=
  if stable (m.event s) then m.fixed s else m.external w s

def walk (m : Host S World) (w : World) : Nat → S → S
  | 0,s => s
  | k+1,s => walk m w k (step m w s)

-- Stop permanently on the first source observation or unlisted effect.
-- The bound includes the pending call, which has not been dispatched.
def capture (m : Host S World) : Nat → S → Option (Nat × S)
  | 0,_ => none
  | k+1,s =>
    if pending (m.event s) then some (0,s)
    else if stable (m.event s) then
      (capture m k (m.fixed s)).map (fun (n,t) => (n+1,t))
    else none

-- Run the observer alongside an actual walk. Once saving is disabled,
-- continue executing even if later calls look eligible again.
def observe (m : Host S World) (w : World) : Nat → S → Bool → Option (Nat × S)
  | 0,_,_ => none
  | k+1,s,armed =>
    if armed && pending (m.event s) then some (0,s)
    else (observe m w k (step m w s) (armed && stable (m.event s))).map
      (fun (n,t) => (n+1,t))

theorem disabled (m : Host S World) (w : World) (k : Nat) (s : S) :
    observe m w k s false = none := by
  induction k generalizing s with
  | zero => rfl
  | succ k ih => simp [observe,ih]

theorem scan (m : Host S World) (w : World) (k : Nat) (s : S) :
    observe m w k s true = capture m k s := by
  induction k generalizing s with
  | zero => rfl
  | succ k ih =>
    cases h : stable (m.event s) <;> simp [observe,capture,h,disabled,step,ih]

theorem first (m : Host S World) (k : Nat) (s t : S) (n : Nat)
    (saved : capture m k s = some (n,t)) :
    n < k ∧ pending (m.event t) ∧
    ∀ w, walk m w n s = t ∧ ∀ i < n, stable (m.event (walk m w i s)) := by
  induction k generalizing s n with
  | zero => simp [capture] at saved
  | succ k ih =>
    rw [capture] at saved
    split at saved
    · simp only [Option.some.injEq,Prod.mk.injEq] at saved
      obtain ⟨rfl,rfl⟩ := saved
      simp [walk, *]
    · split at saved
      · rename_i h
        cases sub : capture m k (m.fixed s) with
        | none => simp [sub] at saved
        | some pair =>
          obtain ⟨j,u⟩ := pair
          simp only [sub,Option.map_some,Option.some.injEq,Prod.mk.injEq] at saved
          obtain ⟨rfl,rfl⟩ := saved
          obtain ⟨lt,p,all⟩ := ih _ _ sub
          refine ⟨Nat.succ_lt_succ lt,p,fun w => ⟨?_,?_⟩⟩
          · simpa only [walk,step,h,ite_true] using (all w).1
          · intro i hi
            cases i with
            | zero => exact h
            | succ i =>
              simpa only [walk,step,h,ite_true] using (all w).2 i (Nat.lt_of_succ_lt_succ hi)
      · contradiction

theorem independent (m : Host S World) (k : Nat) (s t : S) (n : Nat)
    (original : World) (saved : observe m original k s true = some (n,t)) (w v : World) :
    m.snapshot (walk m w n s) = m.snapshot (walk m v n s) := by
  rw [scan] at saved
  have all := (first m k s t n saved).2.2
  rw [(all w).1,(all v).1]

theorem lookup {Response : Type} (m : Host S World) (k : Nat) (s t : S) (n : Nat)
    (original : World) (saved : observe m original k s true = some (n,t))
    (call : World → Checkpoint.State → Restart.Request → BitVec 64 × Response)
    (w : World) (fresh : Restart.Memory) (c : Restart.Context) (limit : Nat)
    (ready : Restart.Ready (m.snapshot t) c) (fits : c.fuel ≤ limit) :
    Restart.replayCall call w (m.snapshot t) fresh limit =
      some (Restart.dispatch call w (m.snapshot (walk m w n s)) c) := by
  rw [scan] at saved
  rw [((first m k s t n saved).2.2 w).1]
  exact Restart.reissue call _ _ _ _ _ ready fits

#print axioms noInput
#print axioms noClock
#print axioms readOnly
#print axioms disabled
#print axioms scan
#print axioms first
#print axioms independent
#print axioms lookup
end PrefixGuard
