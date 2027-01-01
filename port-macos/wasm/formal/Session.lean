-- SPDX-License-Identifier: Apache-2.0
-- Concatenated after Boundary.lean. Model object+link builds, including
-- errors. Check-only requests and the disk cache use separate contracts.
namespace Session
open Checkpoint

-- A prefix program can inspect library responses adaptively. The first
-- user-source request suspends *before* that observation. There are no
-- observations of sources in the type of a library continuation.
inductive Prefix where
  | lookup (path : String) (next : Option (List UInt8) → Prefix)
  | suspend (s : State)

abbrev Library := String → Option (List UInt8)
def pause (lib : Library) : Prefix → State
  | .lookup path next => pause lib (next (lib path))
  | .suspend s => s

variable {Files Result : Type}

def cold (lib : Library) (finish : State → Files → Result) (files : Files) :
    Prefix → Result
  | .lookup path next => cold lib finish files (next (lib path))
  | .suspend s => finish s files

theorem restart (lib : Library) (finish : State → Files → Result) (files : Files)
    (p : Prefix) :
    finish (resume (pause lib p)) files = cold lib finish files p := by
  induction p with
  | lookup path next ih => exact ih (lib path)
  | suspend s => simp [cold, pause, resume, restore]

-- A request includes the root, mode and ordered module bytes. key can be
-- any representation that separates distinct requests on this domain.
variable {Key : Type} [DecidableEq Key]
variable (key : Files → Key) (keep : Result → Bool)
variable (build : Files → Result)
abbrev Entry (K R : Type) := Option (K × R)

def lookup (cache : Entry Key Result) (f : Files) : Result :=
  match cache with
  | none => build f
  | some (k,r) => if key f = k then r else build f

def run : Entry Key Result → List Files → List Result
  | _, [] => []
  | cache, f::fs =>
    let r := lookup key build cache f
    r :: run (if keep r then some (key f,r) else cache) fs

def valid (cache : Entry Key Result) : Prop :=
  ∀ k r, cache = some (k,r) → ∃ f, key f = k ∧ build f = r

theorem history (separates : Function.Injective key) (fs : List Files)
    (cache : Entry Key Result) (ok : valid key build cache) :
    run key keep build cache fs = fs.map build := by
  induction fs generalizing cache with
  | nil => rfl
  | cons f fs ih =>
    have hit : lookup key build cache f = build f := by
      cases cache with
      | none => rfl
      | some pair =>
        obtain ⟨k,r⟩ := pair
        obtain ⟨g,kg,rg⟩ := ok k r rfl
        simp only [lookup]
        split
        · rename_i eq
          rw [separates (eq.trans kg.symm), rg]
        · rfl
    rw [run, hit, List.map_cons]
    apply congrArg (List.cons (build f))
    apply ih
    split
    · intro k r stored
      exact ⟨f, by simpa using stored⟩
    · exact ok

theorem builds (separates : Function.Injective key) (lib : Library)
    (start : Files → Prefix) (finish : State → Files → Result) (fs : List Files) :
    run key keep (fun f => finish (resume (pause lib (start f))) f) none fs =
      fs.map (fun f => cold lib finish f (start f)) := by
  rw [history key keep _ separates fs none (by simp [valid])]
  simp only [restart]

#print axioms restart
#print axioms builds
end Session

namespace Session

-- A snapshot contains an ordered list of path and byte pairs. Sorting is
-- a performance choice. Any difference in ordering can only cause a miss.
structure Inputs where
  root : String
  slow : Bool
  files : List (String × List UInt8)
  deriving DecidableEq

def sameFiles : List (String × List UInt8) → List (String × List UInt8) → Bool
  | [], [] => true
  | (p,b)::xs, (q,c)::ys => decide (p = q) && decide (b = c) && sameFiles xs ys
  | _, _ => false

def same (x y : Inputs) : Bool :=
  decide (x.root = y.root) && decide (x.slow = y.slow) && sameFiles x.files y.files

theorem paths (xs ys : List (String × List UInt8)) :
    sameFiles xs ys = true ↔ xs = ys := by
  induction xs generalizing ys with
  | nil => cases ys <;> simp [sameFiles]
  | cons x xs ih =>
    cases x
    cases ys with
    | nil => simp [sameFiles]
    | cons y ys => cases y; simp [sameFiles, ih, and_assoc]

theorem equal (x y : Inputs) : same x y = true ↔ x = y := by
  cases x
  cases y
  simp [same, paths, and_assoc]

variable {Result : Type}
variable (build : Inputs → Result) (keep : Result → Bool)

-- A successful application is retained. Failures leave the last entry
-- intact, even after an arbitrary number of intervening requests.
def requests : Entry Inputs Result → List Inputs → List Result
  | _, [] => []
  | prev, f::fs =>
    let hit := match prev with
      | none => none
      | some (g,r) => if same f g then some r else none
    match hit with
    | some r => r :: requests prev fs
    | none =>
      let r := build f
      r :: requests (if keep r then some (f,r) else prev) fs

theorem direct (fs : List Inputs) (prev : Entry Inputs Result)
    (ok : ∀ g r, prev = some (g,r) → build g = r) :
    requests build keep prev fs = fs.map build := by
  induction fs generalizing prev with
  | nil => rfl
  | cons f fs ih =>
    have miss : requests build keep (if keep (build f) then some (f,build f) else prev) fs =
        fs.map build := by
      apply ih
      split
      · intro g r h
        simp at h
        rw [← h.1, ← h.2]
      · exact ok
    cases prev with
    | none => simpa [requests] using miss
    | some pair =>
      obtain ⟨g,r⟩ := pair
      by_cases eq : f = g
      · subst g
        simp [requests, equal, ok f r rfl, ih _ ok]
      · simpa [requests, equal, eq] using miss

theorem exactSession (lib : Library) (start : Inputs → Prefix)
    (finish : Checkpoint.State → Inputs → Result) (fs : List Inputs) :
    requests (fun f => finish (Checkpoint.resume (pause lib (start f))) f) keep none fs =
      fs.map (fun f => cold lib finish f (start f)) := by
  rw [direct _ _ fs none (by simp)]
  simp only [restart]

#print axioms equal
#print axioms direct
#print axioms exactSession
end Session
