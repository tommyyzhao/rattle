-- SPDX-License-Identifier: Apache-2.0
namespace Address
open Access
abbrev Bank := Nat → Reg
abbrev Bytes := List Int

def size (i : Nat) := i / 2^30
def width (i : Nat) := 2^size i
def kind (i : Nat) := i / 2^22 % 4
def base (i : Nat) := i / 32 % 32
def scaled (i : Nat) := i / 2^24 % 2 = 1
instance (i : Nat) : Decidable (scaled i) := by unfold scaled; infer_instance

def mode (i : Nat) := if scaled i then 0 else i / 1024 % 4
def valid (i : Nat) : Bool :=
  decide (i < 2^32 ∧ (i / 2^24 % 64 = 57 ∨
    (i / 2^24 % 64 = 56 ∧ i / 2^21 % 2 = 0)) ∧
    (kind i < 2 ∨ size i + kind i ≤ 4) ∧ (mode i % 2 = 0 ∨ base i ≠ 31))

-- Independent signed field and interpreter-style 32-bit shifts.
def delta (i : Nat) : Int :=
  if scaled i then ↑((i / 1024 % 4096) * width i)
  else let f := i / 4096 % 512
       if f < 256 then ↑f else (f : Int) - 512

def guestDelta (i : Nat) : Int :=
  if scaled i then ↑((i / 1024 % 4096) <<< size i)
  else Branches.sx (i / 4096 : Nat) 9

theorem displacement (i : Nat) : delta i = guestDelta i := by
  simp only [delta,guestDelta,width,Nat.shiftLeft_eq]
  split
  · rfl
  · simp [Branches.sx]
    split <;> split <;> omega

-- Local 0 holds fuel. Local k+1 denotes Xk. Register 31 reads zero.
def source : Bytes → Option (Nat × Bytes)
  | 66::0::xs => some (31,xs)
  | 32::k::xs => if 1 ≤ k ∧ k ≤ 31 then some (k.toNat-1,xs) else none
  | _ => none

def before (cs : Bytes) : Option (Nat × Int) := do
  let (n,tail) ← source cs
  match tail with
  | [33,36] => return (n,0)
  | 66::xs =>
    let (d,[124,33,36]) ← Branches.read xs | none
    return (n,d)
  | _ => none

-- Read optional base update and mandatory i32.wrap_i64 of local 36.
abbrev Update := Option (Nat × Int × Int)
def after (cs : Bytes) : Option Update := do
  if cs = [32,36,167] then return none
  let (n,66::tail) ← source cs | none
  let (d,[124,33,k,32,36,167]) ← Branches.read tail | none
  return some (n,d,k)

def update (i : Nat) : Update :=
  if mode i % 2 = 1 then some (base i,delta i,↑(base i+1)) else none

def check (i lo hi pc j : Nat) (pre test post : Bytes) : Bool :=
  valid i && decide (before pre = some (base i,if mode i = 1 then 0 else delta i)) &&
  MemoryGuard.check (kind i == 0) (width i) lo hi pc j test &&
  decide (after post = some (update i))

def get (b : Bank) (n : Nat) : Reg := if n = 31 then 0 else b n
def change (b : Bank) (n : Nat) (v : Reg) : Bank := fun r => if r = n then v else b r

def writeback (b : Bank) : Update → Bank
  | none => b
  | some (n,d,k) => change b (k.toNat-1) (get b n + BitVec.ofInt 64 d)

def guest (b : Bank) (i : Nat) :=
  step (get b (base i)) (BitVec.ofInt 64 (guestDelta i)) (mode i)

def next (b : Bank) (i : Nat) :=
  if mode i % 2 = 1 then change b (base i) (guest b i).2 else b

inductive Outcome where
  | retry (pc charge : Int) (regs : Bank)
  | access (a : Nat) (regs : Bank)

def run (b : Bank) (pages : BitVec 32) (pre test post : Bytes) : Option Outcome := do
  let (n,d) ← before pre
  let a := get b n + BitVec.ofInt 64 d
  let g ← MemoryGuard.decode test
  match MemoryGuard.evaluate a pages g with
  | some (pc,j) => return .retry pc j b
  | none => return .access (a.setWidth 32).toNat (writeback b (← after post))

theorem address (b : Bank) (i : Nat) :
    get b (base i) + BitVec.ofInt 64 (if mode i = 1 then 0 else delta i) =
      (guest b i).1 := by
  by_cases h : mode i = 1 <;> simp [guest,step,h,displacement]

theorem updated (b : Bank) (i : Nat) :
    writeback b (update i) = next b i := by
  by_cases h : mode i % 2 = 1 <;> simp [update,next,guest,step,h,writeback,displacement]

theorem execute {i lo hi pc j : Nat} {pre test post : Bytes}
    (h : check i lo hi pc j pre test post) (b : Bank) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    run b pages pre test post =
    if MemoryGuard.allowed (guest b i).1.toNat pages.toNat (width i) lo hi (kind i == 0)
    then some (.access (guest b i).1.toNat (next b i))
    else some (.retry pc j b) := by
  simp only [check,Bool.and_eq_true,decide_eq_true_eq] at h
  obtain ⟨⟨⟨_,addr⟩,guarded⟩,wb⟩ := h
  have verdict := MemoryGuard.decision guarded (guest b i).1 pages hp
  cases hg : MemoryGuard.decode test with
  | none => simp [hg] at verdict
  | some g =>
    split
    · rename_i ok
      rw [ite_eq_left ok] at verdict
      have full := MemoryGuard.proceed guarded (guest b i).1 pages hp verdict
      simp only [hg,Option.map_some,Option.some.injEq] at verdict
      simp only [run,addr,hg,address,verdict,wb,updated,full.2.2.1,bind,pure,Option.bind]
    · rename_i bad
      simp only [ite_eq_right bad,hg,Option.map_some,Option.some.injEq] at verdict
      simp [run,addr,hg,address,verdict]

-- A store reads the data register after writeback, also for Rt = Rn.
theorem storeValue (b : Bank) (i : Nat) (ok : valid i) :
    get (next b i) (i%32) =
      if i%32 = base i ∧ mode i % 2 = 1 then (guest b i).2 else get b (i%32) := by
  simp only [valid,decide_eq_true_eq] at ok
  unfold get next change
  split <;> split <;> simp_all <;> omega

-- A guard failure occurs before the update even for pre-indexing.
theorem resume {i lo hi pc j : Nat} {pre test post : Bytes}
    (h : check i lo hi pc j pre test post) (b : Bank) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (bad : ¬ MemoryGuard.allowed (guest b i).1.toNat pages.toNat (width i) lo hi (kind i == 0))
    (fuel count : Nat) (entry : count ≤ fuel) (pos : j < count) :
    run b pages pre test post = some (.retry pc j b) ∧
    Trace.Run count fuel (fuel-j) j ∧ 0 < fuel-j ∧
    fuel-j-1 = fuel-Trace.cost count (.branch j) := by
  rw [execute h b pages hp,ite_eq_right bad]
  exact ⟨rfl,retry fuel count j entry pos⟩

-- For a store, use the post-update register file. The address and
-- width come from the instruction. All fetches in the range survive.
theorem stable {i lo hi pc j addr : Nat} {pre test post : Bytes} {regs : Bank}
    (h : check i lo hi pc j pre test post) (b : Bank) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) (writing : kind i = 0)
    (pass : run b pages pre test post = some (.access addr regs))
    (mem : Nat → Nat) (p : Nat) (low : lo ≤ p) (high : p+4 ≤ hi) :
    Boundary.fetch (store mem addr (width i) (get regs (i%32)).toNat) p =
      Boundary.fetch mem p := by
  rw [execute h b pages hp] at pass
  split at pass
  · rename_i ok
    cases pass
    simp only [check,Bool.and_eq_true] at h
    have guardOk := h.1.2
    have decision := MemoryGuard.decision guardOk (guest b i).1 pages hp
    rw [ite_eq_left ok] at decision
    exact (MemoryGuard.proceed guardOk _ pages hp decision).2.2.2
      (by simp [writing]) mem _ p low high
  · simp at pass

-- Arbitrary finite histories of admitted stores with a common protected
-- range. Each event may use different operands, pages and guard bytes.
inductive Stores (lo hi : Nat) : (Nat → Nat) → (Nat → Nat) → Prop where
  | empty (m) : Stores lo hi m m
  | append {m m' i pc j addr pre test post b regs pages}
      (prior : Stores lo hi m m')
      (checked : check i lo hi pc j pre test post)
      (hp : 64 ≤ BitVec.toNat (pages : BitVec 32) ∧ pages.toNat ≤ 65536)
      (writing : kind i = 0)
      (pass : run b pages pre test post = some (.access addr regs)) :
      Stores lo hi m (store m' addr (width i) (get regs (i%32)).toNat)

theorem history {lo hi : Nat} {m m' : Nat → Nat}
    (steps : Stores lo hi m m') (p : Nat) (low : lo ≤ p) (high : p+4 ≤ hi) :
    Boundary.fetch m' p = Boundary.fetch m p := by
  induction steps with
  | empty => rfl
  | append _ h hp writing pass ih =>
    exact (stable h _ _ hp writing pass _ p low high).trans ih

-- Reuse a mixed trace certificate after such writes to data memory.
theorem reuse {lo hi : Nat} {m m' : Nat → Nat} {offsets image : Package.Bytes}
    {stack : RegisterStack.Stack} {state : FlagWrite.State} {fuel : Frame.Word}
    (steps : Stores lo hi m m')
    (range : ∀ off ∈ offsets, lo ≤ Package.base+off ∧ Package.base+off+4 ≤ hi)
    (ok : MixedTrace.Agreement (MixedTrace.sites
      (fun off => Boundary.fetch m (Package.base+off)) offsets)
      (Package.base + offsets.headD 0) image stack state fuel) :
    MixedTrace.Agreement (MixedTrace.sites
      (fun off => Boundary.fetch m' (Package.base+off)) offsets)
      (Package.base + offsets.headD 0) image stack state fuel := by
  have eq : MixedTrace.sites (fun off => Boundary.fetch m' (Package.base+off)) offsets =
      MixedTrace.sites (fun off => Boundary.fetch m (Package.base+off)) offsets := by
    apply List.map_congr_left
    intro pair hp
    obtain ⟨low,high⟩ := range pair.1 (List.of_mem_zip hp).1
    simp only [history steps _ low high]
  rw [eq]
  exact ok

#print axioms displacement
#print axioms address
#print axioms updated
#print axioms execute
#print axioms storeValue
#print axioms resume
#print axioms stable
#print axioms history
#print axioms reuse
end Address
