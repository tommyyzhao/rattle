-- SPDX-License-Identifier: Apache-2.0
-- A contiguous register program followed by B head. Derive the entire
-- serialized module from the words, with no caller-supplied byte slices.
namespace RegisterLoop
open Frame (Bank Word enter commit)
open Registers
open BranchBytes (guardBytes lapBytes readGuard readLap)
open Package (Bytes)

def address (off : Nat) : Bytes :=
  65 :: (Branches.encode 5 (0x200000 + (off : Int))).map Int.toNat

def entry (pc n : Nat) : Bytes :=
  (List.range 31).flatMap (fun k => address (8*k) ++ [41,3,0,33,k+1]) ++
  address 768 ++ [53,2,0,33,32,66] ++ (Branches.encode 5 pc).map Int.toNat ++
  [33,37] ++ (guardBytes n).map Int.toNat

def finish (n : Nat) : Bytes :=
  (lapBytes n).map Int.toNat ++
  (List.range 31).flatMap (fun k => address (8*k) ++ [32,k+1,55,3,0]) ++
  address 768 ++ [32,32,62,2,0] ++ address 776 ++ [32,37,55,3,0,32,0,11]

def instructions (xs : List Inst) := xs.flatMap (fun i => encode (emit i))

def back (pc count last : Nat) : Bool :=
  decide (0x400000 ≤ pc ∧ pc % 4 = 0 ∧ count < 512 ∧ last < 2^31) &&
    BranchBytes.direct (pc+4*count : Nat) pc last []

def check (pc : Nat) (ws : List Nat) (last : Nat) (image : Bytes) : Bool :=
  match ws.mapM decode with
  | none => false
  | some xs => back pc ws.length last &&
      TraceModule.validate image (entry pc (ws.length+1)) [instructions xs] (finish (ws.length+1))

theorem target {pc count last : Nat} (ok : back pc count last) (lr : Int) :
    count+1 ≤ 512 ∧
    Branches.direct (pc+4*count : Nat) last pc lr false = some ((pc : Int),lr) := by
  obtain ⟨bounds,direct⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨_,_,cap,small⟩ := of_decide_eq_true bounds
  obtain ⟨saved,_,jump,eq⟩ := BranchBytes.link direct lr
  simp [show ¬last ≥ 2^31 by omega] at eq jump
  exact ⟨cap,eq ▸ jump⟩

-- The body operates on the same local bank until the guard exits.
-- Only the lap updates local zero. No implicit spill between turns.
def recharge (ls : Bank) (left : Word) : Bank := fun i => if i = 0 then left else ls i

inductive Spins (guardCode lapCode : List Int) (body : Bytes)
    (stack : RegisterStack.Stack) : Bank → Bank → Prop where
  | done {ls : Bank} (stop : readGuard (ls 0) guardCode = some true) :
      Spins guardCode lapCode body stack ls ls
  | turn {ls next out : Bank} {left : Word}
      (go : readGuard (ls 0) guardCode = some false)
      (run : RegisterStack.Runs body ls stack next stack)
      (charge : readLap (next 0) lapCode = some left)
      (more : Spins guardCode lapCode body stack (recharge next left) out) :
      Spins guardCode lapCode body stack ls out

def unroll (turns : Nat) (xs : List Inst) := (List.replicate turns xs).flatten

theorem execution {n : Nat} (pos : 0 < n) (cap : n ≤ 512)
    (xs : List Inst) (law : ∀ i ∈ xs, valid i) (stack : RegisterStack.Stack)
    (turns : Nat) (left : Word) (stop : left.toNat < n)
    (mem : Bank) (fuel : Word) (budget : fuel.toNat = turns*n + left.toNat) :
    Spins (guardBytes n) (lapBytes n) (instructions xs) stack (enter mem fuel)
      (enter ((unroll turns xs).foldl step mem) left) := by
  induction turns generalizing mem fuel with
  | zero =>
    have same : fuel = left := BitVec.eq_of_toNat_eq (by simpa using budget)
    subst fuel
    exact .done ((BranchBytes.guardAndLap pos cap left).1.trans (by simp [stop]))
  | succ t ih =>
    rw [Nat.succ_mul] at budget
    obtain ⟨guardOk,chargeOk⟩ := BranchBytes.guardAndLap pos cap fuel
    have go : readGuard fuel (guardBytes n) = some false :=
      guardOk.trans (by simp [show ¬fuel.toNat < n by omega])
    obtain ⟨next,cost,rest⟩ := chargeOk go
    have more := ih (xs.foldl step mem) next (by omega)
    rw [unroll,List.replicate_succ,List.flatten_cons,List.foldl_append]
    refine .turn go (RegisterStack.body xs mem fuel stack law) cost ?_
    have update : recharge (enter (xs.foldl step mem) fuel) next =
        enter (xs.foldl step mem) next := by
      funext i
      by_cases h : i = 0 <;> simp [recharge,enter,h]
    rw [update]
    exact more

theorem spill (xs : List Inst) (law : ∀ i ∈ xs, valid i) (turns : Nat)
    (mem : Bank) (left : Word) :
    commit mem (enter ((unroll turns xs).foldl step mem) left) =
      (unroll turns xs).foldl step mem := by
  have bounds : ∀ i ∈ unroll turns xs, i.d < 32 := by
    intro i hi
    obtain ⟨ys,h,k⟩ := List.mem_flatten.mp hi
    have eq := (List.mem_replicate.mp h).2
    subst ys
    exact (law i k).1
  have eq := writeback _ mem left bounds
  rw [sequence,Option.map_some] at eq
  exact Option.some.inj eq

theorem literal (k : Nat) (n : Int) :
    ((Branches.encode k n).map Int.toNat).map Int.ofNat = Branches.encode k n := by
  induction k generalizing n with
  | zero => rfl
  | succ k ih =>
    rw [Branches.encode]
    split
    · simp [Int.toNat_of_nonneg (show 0 ≤ n%128 by omega)]
    · simp only [List.map_cons,ih]
      exact congrArg (fun a => a :: Branches.encode k (n/128)) (Int.toNat_of_nonneg (by omega))

def codeBytes (fragment : List Int) := (fragment.map Int.toNat).map Int.ofNat

-- On resume vm.rs indexes the saved array directly, including index 31.
-- The register model uses an explicit zero operand instead.
def resume (saved : Bank) : Bank := fun off => if off = 248 then 0 else saved off

def arrayStep (mem : Bank) (i : Inst) : Bank :=
  let value := arm i.op (mem (8*i.n)) (mem (8*i.m)) (mem (8*i.acc))
  fun off => if i.d ≠ 31 ∧ off = 8*i.d then value else mem off

theorem arrayRun (xs : List Inst) (mem : Bank) (zero : mem 248 = 0) :
    xs.foldl arrayStep mem = xs.foldl step mem ∧ (xs.foldl arrayStep mem) 248 = 0 := by
  induction xs generalizing mem with
  | nil => exact ⟨rfl,zero⟩
  | cons i xs ih =>
    have operand (k : Nat) : Frame.operand mem k = mem (8*k) := by
      by_cases z : k = 31
      · subst k
        exact zero.symm
      · simp [Frame.operand,z]
    have same : arrayStep mem i = step mem i := by simp only [arrayStep,step,operand]
    have clean : step mem i 248 = 0 := by
      simp [step,show ¬(i.d ≠ 31 ∧ 248 = 8*i.d) by omega,zero]
    rw [List.foldl_cons,List.foldl_cons,same]
    exact ih _ clean

def Agreement (pc last : Nat) (ws image : Bytes)
    (mem : Bank) (fuel : Word) (stack : RegisterStack.Stack) (lr : Int) : Prop :=
    let n := ws.length+1
    ∃ xs final left,
      ws.mapM decode = some xs ∧
      Branches.direct (pc+4*ws.length : Nat) last pc lr false = some ((pc : Int),lr) ∧
      image = TraceModule.envelope (entry pc n ++ instructions xs ++ finish n) ∧
      Spins (codeBytes (guardBytes n)) (codeBytes (lapBytes n))
        (TraceModule.atSite image (entry pc n) [] (instructions xs).length)
        stack (enter mem fuel) final ∧
      final 0 = left ∧ left.toNat = fuel.toNat % n ∧
      commit mem final = (unroll (fuel.toNat / n) xs).foldl step mem

theorem accepted {pc last : Nat} {ws image : Bytes} (ok : check pc ws last image)
    (mem : Bank) (fuel : Word) (stack : RegisterStack.Stack) (lr : Int) :
    Agreement pc last ws image mem fuel stack lr := by
  unfold Agreement
  unfold check at ok
  cases decodedWords : ws.mapM decode with
  | none => simp [decodedWords] at ok
  | some xs =>
    rw [decodedWords] at ok
    obtain ⟨edge,layout⟩ := Bool.and_eq_true_iff.mp ok
    obtain ⟨cap,jump⟩ := target edge lr
    let n := ws.length+1
    let left := BitVec.ofNat 64 (fuel.toNat % n)
    have pos : 0 < n := Nat.succ_pos _
    have stop := Nat.mod_lt fuel.toNat pos
    have remEq : left.toNat = fuel.toNat % n :=
      Nat.mod_eq_of_lt (Nat.lt_of_lt_of_le stop (Nat.le_trans cap (by decide)))
    have budget : fuel.toNat = fuel.toNat / n * n + left.toNat := by
      rw [remEq,Nat.mul_comm,Nat.add_comm,Nat.mod_add_div]
    have law := fields ws xs decodedWords
    have run := execution pos cap xs law stack _ left (remEq.symm ▸ stop) mem fuel budget
    have loc := TraceModule.located (before:=[]) (after:=[]) (chunk:=instructions xs) layout
    refine ⟨xs,_,left,rfl,jump,?_,?_,rfl,remEq,spill xs law (fuel.toNat/n) mem left⟩
    · simpa using TraceModule.layout layout
    · rw [loc]
      have g : codeBytes (guardBytes n) = guardBytes n := by
        simp only [codeBytes,BranchBytes.guardBytes,List.map_append,literal]
        rfl
      have l : codeBytes (lapBytes n) = lapBytes n := by
        simp only [codeBytes,BranchBytes.lapBytes,List.map_append,literal]
        rfl
      rw [g,l]
      exact run

theorem resumed {pc last : Nat} {ws image : Bytes} (ok : check pc ws last image)
    (saved : Bank) (fuel : Word) (stack : RegisterStack.Stack) :
    let n := ws.length+1
    ∃ xs final,
      ws.mapM decode = some xs ∧
      Spins (codeBytes (guardBytes n)) (codeBytes (lapBytes n))
        (TraceModule.atSite image (entry pc n) [] (instructions xs).length)
        stack (enter (resume saved) fuel) final ∧
      (final 0).toNat = fuel.toNat % n ∧
      commit (resume saved) final =
        (unroll (fuel.toNat / n) xs).foldl arrayStep (resume saved) ∧
      commit (resume saved) final 248 = 0 ∧
      commit (resume saved) final 784 = saved 784 := by
  obtain ⟨xs,final,left,h,_,_,run,value,remaining,out⟩ :=
    accepted ok (resume saved) fuel stack 0
  have eq := arrayRun (unroll (fuel.toNat / (ws.length+1)) xs) (resume saved) rfl
  refine ⟨xs,final,h,run,value.symm ▸ remaining,out.trans eq.1.symm,?_,rfl⟩
  rw [out,← eq.1]
  exact eq.2

-- Bind every decoded word and the branch to the initialized guest image.
def fromFile (file : Bytes) (off count : Nat) (image : Bytes) : Bool :=
  decide (count < 512 ∧ off + 4*count + 4 ≤ file.length) &&
    check (Package.base+off)
      ((List.range count).map (fun i => Boundary.fileWord file (off+4*i)))
      (Boundary.fileWord file (off+4*count)) image

theorem loaded {file image : Bytes} {off count : Nat} (ok : fromFile file off count image)
    (runtime : Bytes) (old : Nat → Nat) (fit : Package.base + file.length ≤ Package.capacity)
    (mem : Bank) (fuel : Word) (stack : RegisterStack.Stack) (lr : Int) :
    let pc := Package.base+off
    ∃ ram, Package.init runtime (runtime ++ Package.segment file) old = some ram ∧
      Agreement pc (Boundary.fetch ram (pc+4*count))
        ((List.range count).map (fun i => Boundary.fetch ram (pc+4*i)))
        image mem fuel stack lr := by
  obtain ⟨bounds,verified⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨_,inside⟩ := of_decide_eq_true bounds
  obtain ⟨ram,init,fetch,_⟩ := Boundary.fetch_loaded runtime file old fit
  have word : ∀ i ≤ count, Boundary.fetch ram (Package.base+off+4*i) =
      Boundary.fileWord file (off+4*i) := by
    intro i hi
    rw [Nat.add_assoc,fetch _ (by omega)]
  have allWords := List.map_congr_left (l:=List.range count)
    (fun i h => word i (Nat.le_of_lt (List.mem_range.mp h)))
  refine ⟨ram,init,?_⟩
  rw [word count (by omega),allWords]
  exact accepted verified mem fuel stack lr

#print axioms arrayRun
#print axioms resumed
#print axioms loaded
#print axioms target
#print axioms execution
#print axioms spill
#print axioms literal
#print axioms accepted
end RegisterLoop
