-- SPDX-License-Identifier: Apache-2.0
namespace Recording

-- Mode 5 and ordinary execution share a guest step. The Boolean marks
-- a scheduling syscall, after advancing the PC and before host service.
-- The private recording buffer is not part of the guest state.
variable {S : Type}
structure Machine (S : Type) where
  pc : S → Nat
  step : S → S × Bool

structure Result (S : Type) where
  event : Nat
  left : Nat
  state : S
  tape : List Nat

def stop (head i pc : Nat) : Nat :=
  if 0 < i ∧ pc = head then i+3
  else if i = 512 ∨ pc < 0x400000 ∨ 0xffffffff < pc then 1 else 0

def record (m : Machine S) (head : Nat) : Nat → Nat → S → Result S
  | 0,_,s => ⟨1,0,s,[]⟩
  | fuel+1,i,s =>
    let event := stop head i (m.pc s)
    if event ≠ 0 then ⟨event,fuel+1,s,[]⟩
    else
      let (t,call) := m.step s
      if call then ⟨2,fuel,t,[m.pc s]⟩
      else
        let r := record m head fuel (i+1) t
        {r with tape := m.pc s :: r.tape}

-- Reference interpreter with exactly the charged instruction count.
def plain (m : Machine S) : Nat → S → S × Bool
  | 0,s => (s,false)
  | k+1,s =>
    let (t,call) := m.step s
    if call then (t,true) else plain m k t

def Exact (m : Machine S) (head fuel i : Nat) (s : S) (r : Result S) : Prop :=
  r.tape.length + r.left = fuel ∧
  i + r.tape.length ≤ 512 ∧
  plain m r.tape.length s = (r.state,decide (r.event = 2)) ∧
  (r.event = 1 ∨ (r.event = 2 ∧ 0 < r.tape.length) ∨
    (r.event = i+r.tape.length+3 ∧ 0 < i+r.tape.length ∧ 0 < r.left ∧ m.pc r.state = head)) ∧
  ∀ j < r.tape.length,
    r.tape[j]? = some (m.pc (plain m j s).1) ∧
    (plain m j s).2 = false ∧ stop head (i+j) (m.pc (plain m j s).1) = 0

theorem exactRun (m : Machine S) (head fuel i : Nat) (s : S) (cap : i ≤ 512) :
    Exact m head fuel i s (record m head fuel i s) := by
  induction fuel generalizing i s with
  | zero => simp [Exact,record,plain,cap]
  | succ fuel ih =>
    rw [record]
    by_cases halted : stop head i (m.pc s) ≠ 0
    · simp only [Exact]
      unfold stop at *
      split <;> rename_i h
      · simp [cap,h.1,h.2,plain]
      · split <;> simp_all [plain]
    · have clear : stop head i (m.pc s) = 0 := by omega
      have next : i+1 ≤ 512 := by
        unfold stop at clear
        split at clear <;> try omega
        split at clear <;> omega
      cases step : m.step s with
      | mk t call =>
        cases call with
        | true =>
          simp [clear,Exact,plain,step,next,Nat.add_comm]
        | false =>
          obtain ⟨balance,bound,run,event,path⟩ := ih (i+1) t next
          simp only [clear,ne_eq,not_true_eq_false,ite_false, Bool.false_eq_true,
            Exact,List.length_cons,plain,step]
          refine ⟨by omega,by omega,run,?_,?_⟩
          · rcases event with h|h|h
            · exact .inl h
            · exact .inr (.inl ⟨h.1,by omega⟩)
            · rw [show i+((record m head fuel (i+1) t).tape.length+1) = i+1+(record m head fuel (i+1) t).tape.length by omega]
              exact .inr (.inr h)
          · intro j lt
            cases j with
            | zero => simp [plain,clear]
            | succ j =>
              simpa [plain,step,show i+(j+1) = i+1+j by omega] using path j (by omega)

theorem handoff (m : Machine S) (head fuel : Nat) (s : S) (pos : 0 < fuel)
    (r : Result S) (eq : record m head fuel 0 s = r) :
    Scheduler.suspended 5 r.event fuel r.left := by
  have ex := exactRun m head fuel 0 s (by decide)
  rw [eq] at ex
  obtain ⟨balance,bound,_,event,_⟩ := ex
  apply (Scheduler.handoff _ _ _ _ pos).mp
  unfold Scheduler.accepted
  rcases event with h|h|h <;> omega

-- A completed path is the first positive return, at a full-width PC.
-- Every tape entry is an actual, representable guest instruction address.
theorem closed (m : Machine S) (fuel : Nat) (s : S) (r : Result S)
    (eq : record m (m.pc s) fuel 0 s = r) (loop : 4 ≤ r.event) :
    0 < r.tape.length ∧ r.tape.length ≤ 512 ∧
    r.event = r.tape.length+3 ∧ r.tape.length + r.left = fuel ∧ 0 < r.left ∧
    r.tape[0]? = some (m.pc s) ∧ m.pc r.state = m.pc s ∧
    plain m r.tape.length s = (r.state,false) ∧
    ∀ j < r.tape.length, ∃ pc, r.tape[j]? = some pc ∧
      0x400000 ≤ pc ∧ pc ≤ 0xffffffff ∧ (j ≠ 0 → pc ≠ m.pc s) := by
  have ex := exactRun m (m.pc s) fuel 0 s (by decide)
  rw [eq] at ex
  obtain ⟨balance,bound,run,event,path⟩ := ex
  rcases event with h|h|⟨ev,len,left,pc⟩
  · omega
  · omega
  have pos : 0 < r.tape.length := by omega
  refine ⟨pos,by omega,by omega,balance,left,(path 0 pos).1,pc,?_,?_⟩
  · simpa [show r.event ≠ 2 by omega] using run
  · intro j lt
    obtain ⟨atPC,_,guarded⟩ := path j lt
    refine ⟨_,atPC,?_⟩
    unfold stop at guarded
    split at guarded <;> try omega
    split at guarded <;> omega

-- Include the recording charge before the checked Wasm grants. A
-- zero-cost retry is possible but the recording itself made progress.
theorem dispatch (m : Machine S) (fuel : Nat) (s : S) (r : Result S)
    (eq : record m (m.pc s) fuel 0 s = r) (loop : 4 ≤ r.event)
    (p : TraceExit.Path) (size : p.n = r.tape.length) (head : p.head = m.pc s)
    {left spent final rest : Nat} (jit : TraceExit.History p r.left left spent)
    (tail : Dispatch.Tail left final rest) :
    p.head = m.pc r.state ∧ p.n + spent + rest + final = fuel ∧ final < fuel ∧
    Scheduler.Slice fuel final (p.n + (spent+rest)) := by
  obtain ⟨pos,_,_,balance,_,_,pc,_⟩ := closed m fuel s r eq loop
  obtain ⟨slice,cost⟩ := TraceExit.dispatch jit tail
  refine ⟨head.trans pc.symm,by omega,by omega,?_⟩
  rw [show p.n = fuel-r.left by omega]
  exact .run _ _ _ _ (by omega) slice

#print axioms exactRun
#print axioms handoff
#print axioms closed
#print axioms dispatch
end Recording

namespace Recording
-- The scheduler accepts a complete tape only at the original PC, with
-- no earlier return among the remaining recorded addresses.
def validTape (head resume : Nat) (tape : List Nat) : Bool :=
  tape[0]? == some head && !((tape.drop 1).contains head) && resume == head

theorem accepted {S : Type} (m : Machine S) (fuel : Nat) (s : S) (r : Result S)
    (eq : record m (m.pc s) fuel 0 s = r) (loop : 4 ≤ r.event) :
    validTape (m.pc s) (m.pc r.state) r.tape = true := by
  obtain ⟨_,_,_,_,_,start,pc,_,all⟩ := closed m fuel s r eq loop
  have fresh : m.pc s ∉ r.tape.drop 1 := by
    intro h
    obtain ⟨j,atJ⟩ := List.mem_iff_getElem?.mp h
    rw [List.getElem?_drop] at atJ
    have bound := List.getElem?_eq_some_iff.mp atJ
    obtain ⟨addr,atAddr,_,_,ne⟩ := all (1+j) bound.choose
    rw [atJ] at atAddr
    exact ne (by omega) (Option.some.inj atAddr).symm
  simp only [List.drop_one] at fresh
  simp [validTape,start,pc,fresh]

#print axioms accepted
end Recording

namespace Recording
open Scheduler

-- One mode-4 hot branch, the recording, its first trace invocation,
-- any remaining segments in this slice and the rest of the process.
theorem turn {S : Type} (m : Machine S) (s : S) (r : Result S)
    {src dst : Pool} {budget grant left spent finish tailCost final rest turns : Nat}
    (change : Step src dst) (positive : 0 < quantum src.live budget)
    (hot : suspended 4 3 (quantum src.live budget) grant)
    (eq : record m (m.pc s) grant 0 s = r) (loop : 4 ≤ r.event)
    (p : TraceExit.Path) (size : p.n = r.tape.length) (head : p.head = m.pc s)
    (jit : TraceExit.History p r.left left spent)
    (tail : Dispatch.Tail left finish tailCost)
    (next : Schedule dst (budget - (quantum src.live budget - finish)) final rest turns) :
    final + (quantum src.live budget - grant + (p.n + (spent+tailCost)) + rest) = budget ∧
    turns + 1 ≤ quantum src.live budget - grant + (p.n + (spent+tailCost)) + rest := by
  have progress := ((Scheduler.handoff _ _ _ _ positive).mpr hot).2.1
  have slice := (dispatch m grant s r eq loop p size head jit tail).2.2.2
  exact shared (.dispatch src dst budget grant finish _ rest final turns change (by omega) slice next)

#print axioms turn
end Recording
