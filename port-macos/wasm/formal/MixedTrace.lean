-- SPDX-License-Identifier: Apache-2.0
-- Relate the ARM path to register stack operations and conditional exits.
namespace MixedTrace
open Frame (Bank Word enter commit)
open Registers
open Package (Bytes)
open RegisterLoop (entry finish recharge)
open BranchBytes (guardBytes lapBytes readGuard readLap)

structure Site where
  pc : Nat
  next : Nat
  w : Nat

def fragment (s : Site) (j : Nat) : Bytes :=
  match decode s.w with
  | some i => encode (emit i)
  | none => if BranchBytes.direct s.pc s.next s.w [] then []
    else (BranchBytes.code s.pc s.next s.w j).map Int.toNat

def validSite (s : Site) (j : Nat) : Bool :=
  match decode s.w with
  | some _ => s.next == s.pc+4
  | none => BranchBytes.direct s.pc s.next s.w [] ||
    BranchBytes.check s.pc s.next s.w j ((fragment s j).map Int.ofNat)

def validPath : List Site → Nat → Bool
  | [],_ => true
  | s::ss,j => validSite s j && validPath ss (j+1)

def body : List Site → Nat → Bytes
  | [],_ => []
  | s::ss,j => fragment s j ++ body ss (j+1)

-- Exit charges are measured from the start of the turn, including
-- instructions that emitted no bytes. None means a complete turn.
abbrev Exit := Option (Int × Nat)

def guest (mem : Bank) (flags : Fin 16) : ContextExit.Context :=
  ⟨fun r => mem (8*r),flags,0⟩

def locals (ls : Bank) (flags : Fin 16) : ContextExit.Context :=
  ⟨fun r => ls (r+1),flags,0⟩

theorem context (mem : Bank) (flags : Fin 16) (fuel : Word) :
    locals (enter mem fuel) flags = guest mem flags := by
  simp [locals,guest,enter,Nat.mul_comm]

-- The guest recognizes B by its opcode. Validation independently
-- checks the signed displacement to the recorded address and rules out BL.
theorem plainJump {s : Site} (ok : BranchBytes.direct s.pc s.next s.w []) (lr : Int) :
    s.w / 2^26 = 5 ∧ Branches.direct s.pc s.w s.next lr false = some ((s.next : Int),lr) := by
  obtain ⟨_,_,_,_,limit,tag,_,empty⟩ := of_decide_eq_true ok
  have small : s.w < 2^31 := by
    apply Nat.lt_of_not_ge
    intro high
    simp [high] at empty
  obtain ⟨saved,_,jump,eq⟩ := BranchBytes.link ok lr
  simp [show ¬s.w ≥ 2^31 by omega] at eq jump
  exact ⟨by omega,eq ▸ jump⟩

-- Reference evaluation stops immediately at the first unrecorded edge.
def evaluate (flags : Fin 16) : List Site → Nat → Bank → Bank × Exit
  | [],_,mem => (mem,none)
  | s::ss,j,mem =>
    match decode s.w with
    | some i => evaluate flags ss (j+1) (step mem i)
    | none =>
      if s.w / 2^26 = 5 then evaluate flags ss (j+1) mem
      else
        let dest := ContextExit.destination (guest mem flags) s.pc s.w
        if dest = s.next then evaluate flags ss (j+1) mem
        else (mem,some (dest,j+1))

inductive Runs (flags : Fin 16) (stack : RegisterStack.Stack) :
    Bytes → Bank → Bank → Exit → Prop where
  | done (ls) : Runs flags stack [] ls ls none
  | arithmetic {code tail ls next final reason}
      (value : RegisterStack.Runs code ls stack next stack)
      (more : Runs flags stack tail next final reason) :
      Runs flags stack (code ++ tail) ls final reason
  | follow {code tail ls final reason w pc}
      (decision : BranchBytes.Runs (locals ls flags) w pc (code.map Int.ofNat) pc 0)
      (more : Runs flags stack tail ls final reason) :
      Runs flags stack (code ++ tail) ls final reason
  | leave {code ls w pc dest} (tail : Bytes) (charge : Nat)
      (decision : BranchBytes.Runs (locals ls flags) w pc (code.map Int.ofNat) dest charge) :
      Runs flags stack (code ++ tail) ls ls (some (dest,charge))

def Outside (a b : Bank) : Prop :=
  ∀ off, 248 ≤ off ∨ off%8 ≠ 0 → b off = a off

def cost : Exit → Nat
  | none => 0
  | some (_,k) => k

theorem oneTurn (flags : Fin 16) (stack : RegisterStack.Stack) (fuel : Word)
    (ss : List Site) (j : Nat) (mem : Bank) (ok : validPath ss j) :
    let result := evaluate flags ss j mem
    Runs flags stack (body ss j) (enter mem fuel) (enter result.1 fuel) result.2 ∧
    Outside mem result.1 ∧
    (result.2 = none ∨ j < cost result.2 ∧ cost result.2 ≤ j+ss.length) := by
  induction ss generalizing j mem with
  | nil => exact ⟨.done _,fun _ _ => rfl,Or.inl rfl⟩
  | cons s ss ih =>
    obtain ⟨site,tail⟩ := Bool.and_eq_true_iff.mp ok
    simp only [evaluate,body,List.length_cons]
    unfold validSite at site
    cases h : decode s.w with
    | some i =>
      have law := fields [s.w] [i] (by simp [h])
      have run := RegisterStack.body [i] mem fuel stack law
      simp only [List.flatMap_cons,List.flatMap_nil,List.append_nil,List.foldl_cons,List.foldl_nil] at run
      obtain ⟨next,frame,bound⟩ := ih _ (step mem i) tail
      simp only [h,fragment]
      refine ⟨.arithmetic run next,?_,?_⟩
      · intro off outside
        rw [frame off outside]
        have d := (law i (by simp)).1
        simp [step,show ¬(i.d ≠ 31 ∧ off = 8*i.d) by omega]
      · rcases bound with e | ⟨lo,hi⟩
        · exact Or.inl e
        · exact Or.inr ⟨by omega,by omega⟩
    | none =>
      obtain ⟨next,frame,bound⟩ := ih _ mem tail
      have longer : (evaluate flags ss (j+1) mem).2 = none ∨
          j < cost (evaluate flags ss (j+1) mem).2 ∧
          cost (evaluate flags ss (j+1) mem).2 ≤ j+(ss.length+1) := by
        rcases bound with e | ⟨lo,hi⟩
        · exact Or.inl e
        · exact Or.inr ⟨by omega,by omega⟩
      cases direct : BranchBytes.direct s.pc s.next s.w [] with
      | true =>
        have tag := (plainJump (s:=s) direct 0).1
        simpa only [h,fragment,direct,tag,ite_true,List.nil_append] using
          (show Runs flags stack (body ss (j+1)) (enter mem fuel)
              (enter (evaluate flags ss (j+1) mem).1 fuel) (evaluate flags ss (j+1) mem).2 ∧
            Outside mem (evaluate flags ss (j+1) mem).1 ∧ _ from ⟨next,frame,longer⟩)
      | false =>
        simp only [h,direct,Bool.false_or] at site
        have decision := BranchBytes.sound site (locals (enter mem fuel) flags)
        rw [context] at decision
        let dest := ContextExit.destination (guest mem flags) s.pc s.w
        have actual : (if ContextExit.taken (guest mem flags) s.w then
            BranchBytes.jump s.pc s.w else (s.pc : Int)+4) = dest := by
          simp only [dest,ContextExit.destination,BranchBytes.jump]
          split <;> rfl
        dsimp only at decision
        rw [actual,← context mem flags fuel] at decision
        obtain ⟨_,_,_,_,_,kind,_,_⟩ := of_decide_eq_true site
        have cond : s.w / 2^26 ≠ 5 := by omega
        rw [ite_eq_right cond]
        by_cases eq : dest = s.next
        · rw [ite_eq_left eq]
          rw [eq,ite_eq_left rfl] at decision
          exact ⟨.follow decision next,frame,longer⟩
        · rw [ite_eq_right eq]
          rw [ite_eq_right (Ne.symm eq)] at decision
          exact ⟨.leave _ _ decision,fun _ _ => rfl,Or.inr ⟨Nat.lt_succ_self j,by simp [cost]⟩⟩

-- Distinguish the architectural cost of a completed lap from the zero
-- immediate charge carried by its continuing branches.
inductive GuestRun (ss : List Site) (head : Nat) (flags : Fin 16) :
    Bank → Nat → Bank → Nat → Int → Prop where
  | short {mem budget} (stop : budget < ss.length) :
      GuestRun ss head flags mem budget mem budget head
  | exit {mem budget out dest k} (fit : ss.length ≤ budget)
      (edge : evaluate flags ss 0 mem = (out,some (dest,k))) :
      GuestRun ss head flags mem budget out (budget-k) dest
  | lap {mem budget next out left dest} (fit : ss.length ≤ budget)
      (step : evaluate flags ss 0 mem = (next,none))
      (more : GuestRun ss head flags next (budget-ss.length) out left dest) :
      GuestRun ss head flags mem budget out left dest

inductive Execute (code : Bytes) (head : Nat) (flags : Fin 16)
    (stack : RegisterStack.Stack) (guardCode lapCode : List Int) :
    Bank → Bank → Int → Prop where
  | short {ls} (stop : readGuard (ls 0) guardCode = some true) :
      Execute code head flags stack guardCode lapCode ls ls head
  | exit {ls next dest k} (fit : readGuard (ls 0) guardCode = some false)
      (bodyRun : Runs flags stack code ls next (some (dest,k))) :
      Execute code head flags stack guardCode lapCode ls
        (recharge next (next 0 - BitVec.ofNat 64 k)) dest
  | lap {ls next out left dest} (fit : readGuard (ls 0) guardCode = some false)
      (bodyRun : Runs flags stack code ls next none)
      (charge : readLap (next 0) lapCode = some left)
      (more : Execute code head flags stack guardCode lapCode (recharge next left) out dest) :
      Execute code head flags stack guardCode lapCode ls out dest

theorem replaceFuel (mem : Bank) (fuel left : Word) :
    recharge (enter mem fuel) left = enter mem left := by
  funext i
  by_cases h : i = 0 <;> simp [enter,recharge,h]

theorem simulate {ss : List Site} (valid : validPath ss 0)
    (pos : 0 < ss.length) (cap : ss.length ≤ 512)
    (head : Nat) (flags : Fin 16) (stack : RegisterStack.Stack) (mem : Bank) (fuel : Word) :
    ∃ (out : Bank) (left : Word) (dest : Int),
      GuestRun ss head flags mem fuel.toNat out left.toNat dest ∧
      Execute (body ss 0) head flags stack (guardBytes ss.length) (lapBytes ss.length)
        (enter mem fuel) (enter out left) dest ∧ Outside mem out := by
  obtain ⟨guardOk,chargeOk⟩ := BranchBytes.guardAndLap pos cap fuel
  by_cases short : fuel.toNat < ss.length
  · exact ⟨mem,fuel,head,.short short,.short (guardOk.trans (by simp [short])),fun _ _ => rfl⟩
  have enough : ss.length ≤ fuel.toNat := Nat.le_of_not_gt short
  have go := guardOk.trans (show some (decide (fuel.toNat < ss.length)) = some false by simp [short])
  have result := oneTurn flags stack fuel ss 0 mem valid
  generalize turn : evaluate flags ss 0 mem = pair at result
  obtain ⟨next,e⟩ := pair
  obtain ⟨run,frame,bound⟩ := result
  cases e with
  | some pair =>
    obtain ⟨dest,k⟩ := pair
    simp [cost] at bound
    have leftEq : (fuel - BitVec.ofNat 64 k).toNat = fuel.toNat-k := by
      have exactCost := Trace.exact_sub ss.length fuel (.branch (k-1)) pos (by simp [Trace.valid]; omega) enough
      simp only [Trace.cost,show k-1+1=k by omega] at exactCost
      omega
    refine ⟨next,fuel - BitVec.ofNat 64 k,dest,?_,?_,frame⟩
    · rw [leftEq]
      exact .exit enough turn
    · rw [← replaceFuel next fuel]
      exact .exit go run
  | none =>
    obtain ⟨rest,lap,spent⟩ := chargeOk go
    have smaller : rest.toNat < fuel.toNat := by omega
    obtain ⟨out,left,dest,reference,more,keep⟩ := simulate valid pos cap head flags stack next rest
    have remaining : rest.toNat = fuel.toNat - ss.length := by omega
    rw [remaining] at reference
    refine ⟨out,left,dest,.lap enough turn reference,.lap go run lap ?_,?_⟩
    · rw [replaceFuel]
      exact more
    · intro off outside
      exact (keep off outside).trans (frame off outside)
termination_by fuel.toNat

-- Offsets select instructions, never Wasm slices. The successor of the
-- last record is the first address even for a noncontiguous trace.
def edges (offsets : List Nat) := offsets.zip (offsets.drop 1 ++ [offsets.headD 0])
def sites (read : Nat → Nat) (offsets : List Nat) : List Site :=
  (edges offsets).map (fun p => ⟨Package.base+p.1,Package.base+p.2,read p.1⟩)

def bounded (file : Bytes) (offsets : List Nat) : Bool :=
  offsets.all (fun off => decide (off%4 = 0 ∧ off+4 ≤ file.length))

theorem fetched {file offsets : Bytes} (bounds : bounded file offsets)
    {ram : Nat → Nat} (read : ∀ i, i+4 ≤ file.length →
      Boundary.fetch ram (Package.base+i) = Boundary.fileWord file i) :
    sites (fun off => Boundary.fetch ram (Package.base+off)) offsets =
      sites (Boundary.fileWord file) offsets := by
  apply List.map_congr_left
  intro p member
  have present : p.1 ∈ offsets := List.of_mem_zip member |>.1
  have valid := of_decide_eq_true (List.all_eq_true.mp bounds _ present)
  simp only [read _ valid.2]

def validate (head : Nat) (ss : List Site) (image : Bytes) : Bool :=
  decide (0 < ss.length ∧ ss.length ≤ 512) && validPath ss 0 &&
    TraceModule.validate image (entry head ss.length) [body ss 0] (finish ss.length)

def check (file offsets image : Bytes) : Bool :=
  bounded file offsets && validate (Package.base + offsets.headD 0)
    (sites (Boundary.fileWord file) offsets) image

theorem writeback {a b : Bank} (frame : Outside a b) (left : Word) :
    commit a (enter b left) = b := by
  funext off
  simp only [commit]
  split
  · simp only [enter,show off/8+1 ≠ 0 by omega,↓reduceIte]
    rw [show (off/8+1-1)*8 = off by omega]
  · exact (frame off (by omega)).symm

def Agreement (ss : List Site) (head : Nat) (image : Bytes)
    (flags : Fin 16) (stack : RegisterStack.Stack) (mem : Bank) (fuel : Word) : Prop :=
  let n := ss.length
  (0 < n ∧ n ≤ 512) ∧ validPath ss 0 ∧
  image = TraceModule.envelope (entry head n ++ body ss 0 ++ finish n) ∧
  ∃ (final : Bank) (pc : Int),
    GuestRun ss head flags mem fuel.toNat (commit mem final) (final 0).toNat pc ∧
    Execute (TraceModule.atSite image (entry head n) [] (body ss 0).length)
      head flags stack (RegisterLoop.codeBytes (guardBytes n))
      (RegisterLoop.codeBytes (lapBytes n)) (enter mem fuel) final pc

theorem accepted {head : Nat} {ss : List Site} {image : Bytes} (ok : validate head ss image)
    (flags : Fin 16) (stack : RegisterStack.Stack) (mem : Bank) (fuel : Word) :
    Agreement ss head image flags stack mem fuel := by
  obtain ⟨a,layout⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨bounds,law⟩ := Bool.and_eq_true_iff.mp a
  obtain ⟨pos,cap⟩ := of_decide_eq_true bounds
  obtain ⟨out,left,pc,ref,run,frame⟩ := simulate law pos cap head flags stack mem fuel
  have loc := TraceModule.located (before:=[]) (after:=[]) (chunk:=body ss 0) layout
  refine ⟨⟨pos,cap⟩,law,by simpa using TraceModule.layout layout,enter out left,pc,?_,?_⟩
  · rw [writeback frame]
    exact ref
  · rw [loc]
    simp only [RegisterLoop.codeBytes,BranchBytes.guardBytes,BranchBytes.lapBytes,
      List.map_append,RegisterLoop.literal]
    exact run

theorem loaded {file offsets image : Bytes} (ok : check file offsets image)
    (runtime : Bytes) (old : Nat → Nat) (fit : Package.base + file.length ≤ Package.capacity)
    (flags : Fin 16) (stack : RegisterStack.Stack) (mem : Bank) (fuel : Word) :
    ∃ ram, Package.init runtime (runtime ++ Package.segment file) old = some ram ∧
      Agreement (sites (fun off => Boundary.fetch ram (Package.base+off)) offsets)
        (Package.base + offsets.headD 0) image flags stack mem fuel := by
  obtain ⟨bounds,verified⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨ram,init,read,_⟩ := Boundary.fetch_loaded runtime file old fit
  refine ⟨ram,init,?_⟩
  rw [fetched bounds read]
  exact accepted verified flags stack mem fuel

#print axioms plainJump
#print axioms context
#print axioms oneTurn
#print axioms replaceFuel
#print axioms simulate
#print axioms fetched
#print axioms writeback
#print axioms accepted
#print axioms loaded
end MixedTrace

namespace MixedTrace
open Frame (Bank)

-- Even an exit at the final instruction must charge a full turn. Use
-- the evaluated prefix bound, without assuming a successful return check.
theorem accounting {ss : List Site} {head fuel left : Nat} {flags : Fin 16}
    {mem out : Bank} {pc : Int} (law : validPath ss 0)
    (ref : GuestRun ss head flags mem fuel out left pc) :
    ∃ spent, Trace.Run ss.length fuel left spent := by
  induction ref with
  | short stop => exact ⟨0,.stop _ stop⟩
  | @exit mem budget out dest k fit edge =>
    have bound := (oneTurn flags [] 0 ss 0 mem law).2.2
    rw [edge] at bound
    simp [cost] at bound
    have h := Trace.Run.leave (n:=ss.length) budget (.branch (k-1)) fit
      (by simp [Trace.valid]; omega) (by simp)
    simp only [Trace.cost,show k-1+1=k by omega] at h
    exact ⟨k,h⟩
  | lap fit _ _ ih =>
    obtain ⟨spent,more⟩ := ih
    exact ⟨_,.turn _ _ _ fit more⟩

theorem dispatch {ss : List Site} {head fuel left final rest : Nat} {flags : Fin 16}
    {mem out : Bank} {pc : Int} (law : validPath ss 0) (pos : 0 < ss.length)
    (grant : fuel ≤ ss.length*1024) (ref : GuestRun ss head flags mem fuel out left pc)
    (next : Dispatch.Tail left final rest) :
    Scheduler.Slice fuel final (fuel-left+rest) ∧ final+(fuel-left+rest) = fuel := by
  obtain ⟨spent,run⟩ := accounting law ref
  have amount := Trace.balance pos run
  have chunk : Trace.Chunks ss.length head fuel left spent := .last _ _ _ grant run
  have charged := Dispatch.charges (.compiled pos chunk next)
  rw [show fuel-left=spent by omega]
  exact ⟨charged,Scheduler.sliceCost charged⟩

theorem unique {ss : List Site} {head fuel left : Nat} {flags : Fin 16}
    {mem out : Bank} {pc : Int} (ref : GuestRun ss head flags mem fuel out left pc)
    {other : Bank} {remaining : Nat} {dest : Int}
    (second : GuestRun ss head flags mem fuel other remaining dest) :
    out = other ∧ left = remaining ∧ pc = dest := by
  induction ref generalizing other remaining dest with
  | short stop =>
    cases second with
    | short => exact ⟨rfl,rfl,rfl⟩
    | exit fit _ | lap fit _ _ => omega
  | exit fit edge =>
    cases second with
    | short => omega
    | exit _ h =>
      rw [edge] at h
      obtain ⟨rfl,rfl,rfl⟩ := by simpa using h
      exact ⟨rfl,rfl,rfl⟩
    | lap _ h _ => simp [edge] at h
  | lap fit step more ih =>
    cases second with
    | short => omega
    | exit _ h => simp [step] at h
    | lap _ h otherRun =>
      rw [step] at h
      cases (Prod.mk.inj h).1
      exact ih otherRun

-- Use the run obtained from the image itself, including its final fuel
-- local. Only the scheduler tail remains an external premise.
theorem handoff {ss : List Site} {head : Nat} {image : Package.Bytes}
    {flags : Fin 16} {stack : RegisterStack.Stack} {mem : Bank} {fuel : Frame.Word}
    (ok : Agreement ss head image flags stack mem fuel)
    (grant : fuel.toNat ≤ ss.length*1024) :
    ∃ (out : Bank) (pc : Int),
      GuestRun ss head flags mem fuel.toNat (Frame.commit mem out) (out 0).toNat pc ∧
      (∀ final rest, Dispatch.Tail (out 0).toNat final rest →
        final + (fuel.toNat - (out 0).toNat + rest) = fuel.toNat) := by
  obtain ⟨⟨pos,_⟩,law,_,out,pc,ref,_⟩ := ok
  exact ⟨out,pc,ref,fun _ _ tail => (dispatch law pos grant ref tail).2⟩

#print axioms handoff
#print axioms accounting
#print axioms dispatch
#print axioms unique
end MixedTrace
