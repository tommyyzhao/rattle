-- SPDX-License-Identifier: Apache-2.0
namespace Restart
open Checkpoint
abbrev Memory := Nat → Nat

-- The host copies nonzero pages to absolute positions in a fresh
-- instance. Each lookup starts with a zero page outside the saved set.
def lookup (number : Nat) : List (Nat × Page) → Page
  | [] => zeroPage
  | (j,p)::rest => if j = number then p else lookup number rest

theorem before (ps : List Page) (k n : Nat) (h : n < k) :
    lookup n (save k ps) = zeroPage := by
  induction ps generalizing k with
  | nil => rfl
  | cons p ps ih =>
    rw [save]
    split
    · exact ih _ (by omega)
    · rw [lookup,ite_eq_right (by omega)]
      exact ih _ (by omega)

theorem page (ps : List Page) (k i : Nat) :
    lookup (k+i) (save k ps) = ps[i]?.getD zeroPage := by
  induction ps generalizing k i with
  | nil => simp [save,lookup]
  | cons p ps ih =>
    rw [save]
    cases i with
    | zero =>
      split
      · subst p
        exact before ps (k+1) k (by omega)
      · simp [lookup]
    | succ i =>
      rw [show k+(i+1) = k+1+i by omega]
      split
      · exact ih (k+1) i
      · rw [lookup,ite_eq_right (by omega)]
        exact ih (k+1) i

def byte (p : Page) (address : Nat) := (p[address%65536]?.getD 0).toNat
def live (ps : List Page) (address : Nat) :=
  byte (ps[address/65536-32]?.getD zeroPage) address
def restored (ps : List Page) (fresh : Memory) (address : Nat) :=
  if address < 0x200000 then fresh address
  else byte (lookup (address/65536) (save 32 ps)) address

theorem readback (ps : List Page) (fresh : Memory) (address : Nat) :
    restored ps fresh address =
      if address < 0x200000 then fresh address else live ps address := by
  unfold restored live
  split
  · rfl
  · have eq := page ps 32 (address/65536-32)
    rw [show 32+(address/65536-32) = address/65536 by omega] at eq
    rw [eq]

theorem bytes (ps : List Page) (fresh : Memory) (address n : Nat)
    (guest : 0x200000 ≤ address) :
    Transfer.read (restored ps fresh) address n = Transfer.read (live ps) address n := by
  induction n generalizing address with
  | zero => rfl
  | succ n ih =>
    rw [Transfer.read,Transfer.read,readback,ite_eq_right (by omega),ih _ (by omega)]

-- Context layout in vm.rs. The integer bank, both vector halves, NZCV,
-- PC and remaining budget all reside in the compiler's first guest page.
structure Context where
  x : Fin 32 → Nat
  v : Fin 32 → Nat
  high : Fin 32 → Nat
  flags : Nat
  pc : Nat
  fuel : Nat

def load (m : Memory) : Context :=
  let slot := fun i => Transfer.read m (0x200000+8*i) 8
  ⟨fun i => slot i.val,fun i => slot (32+i.val),fun i => slot (64+i.val),
    Transfer.read m 0x200300 4,slot 97,slot 98⟩

theorem context (ps : List Page) (fresh : Memory) :
    load (restored ps fresh) = load (live ps) := by
  have slot (i : Nat) := bytes ps fresh (0x200000+8*i) 8 (by omega)
  simp only [load,slot,bytes ps fresh 0x200300 4 (by decide)]


-- The lookup has not happened at suspension. Keep the descriptor
-- counter and allocation cursor, and supply the current file tree.
structure Request where
  args : List Nat
  descriptor : Nat
  next : Nat
  deriving DecidableEq

def request (c : Context) (s : State) : Request :=
  ⟨[c.x 0,c.x 7,c.x 6,c.x 2,c.x 10,c.x 8,c.x 9],s.descriptor,s.next⟩

def eligible (number : Nat) : Bool :=
  number == 257 || number == 262 || number == 332

def enter (c : Context) (limit : Nat) : Context :=
  {c with x := fun r => if r = 31 then 0 else c.x r, fuel := min limit c.fuel}

def advance (c : Context) (result : Nat) : Context :=
  {c with x := fun r => if r = 0 then result else if r = 30 then c.pc+4 else c.x r,
          pc := c.pc+4, fuel := c.fuel-1}

theorem budget (c : Context) (limit used : Nat)
    (saved : c.fuel = limit-used) (pos : used < limit) (grant : Nat) :
    (enter c grant).fuel = min grant (limit-used) ∧
    (grant ≥ limit-used → (advance (enter c grant) 0).fuel + used + 1 = limit) := by
  simp [enter,advance,saved]
  omega

theorem entry (c : Context) (limit : Nat) (zero : c.x 31 = 0) (fits : c.fuel ≤ limit) :
    enter c limit = c := by
  have eq : (fun r : Fin 32 => if r = 31 then 0 else c.x r) = c.x := by
    funext r
    split
    · subst r; exact zero.symm
    · rfl
  simp [enter,eq,Nat.min_eq_right fits]

-- The host response includes any changes to the file table or memory.
-- The continuation may retain a diagnostic or failure instead of code.
variable {Files Response : Type}
def dispatch (call : Files → State → Request → BitVec 64 × Response)
    (files : Files) (s : State) (c : Context) : Context × Response :=
  let answer := call files s (request c s)
  (advance c answer.1.toNat,answer.2)

def replayCall (call : Files → State → Request → BitVec 64 × Response)
    (files : Files) (s : State) (fresh : Memory) (limit : Nat) : Option (Context × Response) :=
  let mem := restored s.pages fresh
  let c := enter (load mem) limit
  if c.fuel = 0 ∨ ¬ eligible (c.x 0) ∨ Transfer.read mem c.pc 4 ≠ 0xd63f0380 then none
  else some (dispatch call files (resume s) c)

-- This assumes a genuine clean suspension at a lookup and an unchanged
-- prefix. The source bytes supplied to the reissued call are arbitrary.
structure Ready (s : State) (c : Context) : Prop where
  captured : load (live s.pages) = c
  zero : c.x 31 = 0
  pending : 0 < c.fuel
  guest : 0x200000 ≤ c.pc
  mapped : c.pc+4 ≤ 2^32
  syscall : Transfer.read (live s.pages) c.pc 4 = 0xd63f0380
  lookup : eligible (c.x 0)

theorem reissue (call : Files → State → Request → BitVec 64 × Response)
    (files : Files) (s : State) (fresh : Memory) (c : Context) (limit : Nat)
    (h : Ready s c) (fits : c.fuel ≤ limit) :
    replayCall call files s fresh limit = some (dispatch call files s c) := by
  simp only [replayCall]
  rw [context,h.captured,entry c limit h.zero fits]
  simp [bytes _ _ c.pc 4 h.guest,h.syscall,h.lookup,Nat.ne_of_gt h.pending,resume,restore]

theorem history (call : Files → State → Request → BitVec 64 × Response)
    (edits : List Files) (s : State) (fresh : Memory) (c : Context) (limit : Nat)
    (h : Ready s c) (fits : c.fuel ≤ limit) :
    edits.map (fun files => replayCall call files s fresh limit) =
      edits.map (fun files => some (dispatch call files s c)) := by
  apply List.map_congr_left
  intro files _
  exact reissue call files s fresh c limit h fits

-- Compose the reissued instruction with library traversal, the rest
-- of compilation and the private exact-result cache. Readiness is only
-- required for the inputs actually requested.
open Session in
theorem session {Result : Type} (lib : Library) (start : Inputs → Prefix)
    (call : Inputs → State → Request → BitVec 64 × Response)
    (finish : Inputs → Context × Response → Result)
    (keep : Option Result → Bool) (fs : List Inputs) (fresh : Inputs → Memory)
    (limit : Inputs → Nat)
    (ready : ∀ f ∈ fs, ∃ c, Ready (pause lib (start f)) c ∧ c.fuel ≤ limit f) :
    requests (fun f => (replayCall call f (pause lib (start f)) (fresh f) (limit f)).map
      (finish f)) keep none fs =
    fs.map (fun f => cold lib (fun s g =>
      some (finish g (dispatch call g s (load (live s.pages))))) f (start f)) := by
  rw [direct _ _ fs none (by simp)]
  apply List.map_congr_left
  intro f hf
  obtain ⟨c,h,fits⟩ := ready f hf
  rw [reissue call _ _ _ c _ h fits,← restart]
  simp only [resume,restore,h.captured,Option.map_some]

#print axioms before
#print axioms page
#print axioms readback
#print axioms bytes
#print axioms context
#print axioms budget
#print axioms entry
#print axioms reissue
#print axioms history
#print axioms session
end Restart
