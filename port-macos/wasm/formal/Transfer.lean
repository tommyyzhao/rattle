-- SPDX-License-Identifier: Apache-2.0
namespace Transfer
open Address
abbrev Memory := Nat → Nat
abbrev State := Bank × Memory

-- Decode every byte remaining after i32.wrap_i64. Require zero alignment
-- exponent and offset. Local 1 holds X0. A drop denotes X31.
def destination : Bytes → Option Nat
  | [26] => some 31
  | [33,k] => if 1 ≤ k ∧ k ≤ 31 then some (k.toNat-1) else none
  | _ => none

abbrev Op := Nat × Nat × Nat

def decode : Bytes → Option Op
  | 49::0::0::xs => do return (1,0,← destination xs)
  | 51::0::0::xs => do return (1,1,← destination xs)
  | 53::0::0::xs => do return (1,2,← destination xs)
  | 41::0::0::xs => do return (1,3,← destination xs)
  | 48::0::0::xs => do return (2,0,← destination xs)
  | 50::0::0::xs => do return (2,1,← destination xs)
  | 52::0::0::xs => do return (2,2,← destination xs)
  | 44::0::0::173::xs => do return (3,0,← destination xs)
  | 46::0::0::173::xs => do return (3,1,← destination xs)
  | xs => do
    let (r,tail) ← source xs
    match tail with
    | [60,0,0] => return (0,0,r)
    | [61,0,0] => return (0,1,r)
    | [62,0,0] => return (0,2,r)
    | [55,0,0] => return (0,3,r)
    | _ => none

-- Little-endian bytes at arbitrary alignment. The store evaluator
-- consumes one byte per step, independently of the range formula.
def read (mem : Memory) (p : Nat) : Nat → Nat
  | 0 => 0
  | n+1 => mem p % 256 + 256 * read mem (p+1) n

def write (mem : Memory) (p v : Nat) : Nat → Memory
  | 0 => mem
  | n+1 => write (fun k => if k = p then v%256 else mem k) (p+1) (v/256) n

theorem written (mem : Memory) (p v count : Nat) :
    write mem p v count = Access.store mem p count v := by
  induction count generalizing mem p v with
  | zero =>
    funext k
    simp [write,Access.store]
    omega
  | succ n ih =>
    rw [write,ih]
    funext k
    unfold Access.store
    by_cases h : k = p
    · subst k
      simp <;> omega
    by_cases inRange : p ≤ k ∧ k < p + (n+1)
    · have inner : p+1 ≤ k ∧ k < p+1+n := by omega
      rw [ite_eq_left inner,ite_eq_left inRange,Nat.div_div_eq_div_mul,
          show k-p = k-(p+1)+1 by omega,Nat.pow_succ,Nat.mul_comm]
    · have outside : ¬ (p+1 ≤ k ∧ k < p+1+n) := by omega
      simp only [ite_eq_right outside,ite_eq_right inRange,ite_eq_right h]

theorem readBound (mem : Memory) (p n : Nat) : read mem p n < 256^n := by
  induction n generalizing p with
  | zero => simp [read]
  | succ n ih =>
    have h := ih (p+1)
    rw [read,Nat.pow_succ]
    omega

def put (b : Bank) (d : Nat) (v : Access.Reg) := if d = 31 then b else change b d v

-- The guest sign-extends modulo the requested destination width.
def guestEffect (b : Bank) (m : Memory) (a op s d : Nat) : State :=
  if op = 0 then (b,Access.store m a (2^s) (get b d).toNat)
  else
    let x := BitVec.ofNat 64 (read m a (2^s))
    let value := if op = 1 then x else BitVec.ofNat 64 (Access.cast x s op)
    (put b d value,m)

def effect (b : Bank) (m : Memory) (a : Nat) (inst : Op) : Option State := do
  let (op,s,d) := inst
  if op = 0 then return (b,write m a (get b d).toNat (2^s))
  let x := BitVec.ofNat 64 (read m a (2^s))
  let value ← if op = 1 then some (read m a (2^s)) else Access.execute x (Access.emit s op)
  return (put b d (BitVec.ofNat 64 value),m)

theorem equivalent (b : Bank) (m : Memory) (a op s d : Nat)
    (validOp : op < 4 ∧ (op < 2 ∨ s+op ≤ 4)) :
    effect b m a (op,s,d) = some (guestEffect b m a op s d) := by
  by_cases zero : op = 0
  · simp [effect,guestEffect,zero,written]
  by_cases one : op = 1
  · simp [effect,guestEffect,one]
  have signed := Access.signed (BitVec.ofNat 64 (read m a (2^s))) s op (by omega)
  simp [effect,guestEffect,zero,one,signed]

theorem readAfter (mem : Memory) (p v n : Nat) :
    read (write mem p v n) p n = v % 256^n := by
  induction n generalizing mem p v with
  | zero => simp [read,Nat.mod_one]
  | succ n ih =>
    rw [write,read,ih,Nat.pow_succ,Nat.mul_comm (256^n),Nat.mod_mul]
    rw [written]
    simp [Access.store,show ¬ (p+1 ≤ p) by omega]

-- Keep the four contiguous slices bound to the entire emitted fragment.
structure Parts where
  pre : Bytes
  test : Bytes
  post : Bytes
  tail : Bytes

def check (i lo hi pc j : Nat) (cs : Bytes) (p : Parts) : Bool :=
  decide (cs = p.pre ++ p.test ++ p.post ++ p.tail) &&
  Address.check i lo hi pc j p.pre p.test p.post &&
  decide (decode p.tail = some (kind i,size i,i%32))

inductive Result where
  | done (state : State)
  | retry (pc charge : Int) (state : State)

def run (p : Parts) (b : Bank) (m : Memory) (pages : BitVec 32) : Option Result := do
  let outcome ← Address.run b pages p.pre p.test p.post
  match outcome with
  | .retry pc charge regs => return .retry pc charge (regs,m)
  | .access a regs => return .done (← effect regs m a (← decode p.tail))

def reference (i pc j : Nat) (b : Bank) (m : Memory) (lo hi : Nat) (pages : BitVec 32) :=
  let a := (guest b i).1.toNat
  if MemoryGuard.allowed a pages.toNat (width i) lo hi (kind i == 0)
  then Result.done (guestEffect (next b i) m a (kind i) (size i) (i%32))
  else Result.retry pc j (b,m)

theorem complete {i lo hi pc j : Nat} {cs : Bytes} {p : Parts}
    (h : check i lo hi pc j cs p) (b : Bank) (m : Memory) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    cs = p.pre ++ p.test ++ p.post ++ p.tail ∧
    run p b m pages = some (reference i pc j b m lo hi pages) := by
  simp only [check,Bool.and_eq_true,decide_eq_true_eq] at h
  obtain ⟨⟨bound,addr⟩,op⟩ := h
  refine ⟨bound,?_⟩
  have legal : kind i < 4 ∧ (kind i < 2 ∨ size i+kind i ≤ 4) := by
    simp only [Address.check,Bool.and_eq_true,valid,decide_eq_true_eq] at addr
    exact ⟨Nat.mod_lt _ (by decide),addr.1.1.1.2.2.1⟩
  unfold run reference
  rw [Address.execute addr b pages hp]
  split <;> simp_all [equivalent _ _ _ _ _ _ legal]

-- Consecutive memory instructions. Validation reads the initial image
-- once, while the guest fetches again from the state after each step.
structure Fragment where
  code : Bytes
  parts : Parts

def accepted (lo hi : Nat) (m : Memory) : Nat → Nat → List Fragment → Bool
  | _,_,[] => true
  | pc,j,f::fs => check (Boundary.fetch m pc) lo hi pc j f.code f.parts &&
      accepted lo hi m (pc+4) (j+1) fs

def jit (pages : BitVec 32) : State → List Fragment → Option Result
  | s,[] => some (.done s)
  | s,f::fs => do
    match ← run f.parts s.1 s.2 pages with
    | .done t => jit pages t fs
    | .retry pc j t => return .retry pc j t

def interpret (pages : BitVec 32) (lo hi : Nat) : State → Nat → Nat → Nat → Result
  | s,_,_,0 => .done s
  | s,pc,j,n+1 =>
    match reference (Boundary.fetch s.2 pc) pc j s.1 s.2 lo hi pages with
    | .done t => interpret pages lo hi t (pc+4) (j+1) n
    | .retry dest charge t => .retry dest charge t

theorem preserved {i lo hi pc j : Nat} {cs : Bytes} {p : Parts}
    (h : check i lo hi pc j cs p) (b : Bank) (m : Memory) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    {t : State} (ok : reference i pc j b m lo hi pages = .done t) :
    Address.Stores lo hi m t.2 := by
  have addr := (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp h).1).2
  unfold reference at ok
  dsimp only at ok
  split at ok
  · rename_i allowed
    cases ok
    unfold guestEffect
    split
    · rename_i store
      exact Address.Stores.append (.empty m) addr hp store
        ((Address.execute addr b pages hp).trans (ite_eq_left allowed))
    · exact .empty m
  · contradiction

theorem retained {lo hi pc j : Nat} {fs : List Fragment} {m m' : Memory}
    (h : accepted lo hi m pc j fs) (writes : Address.Stores lo hi m m') :
    accepted lo hi m' pc j fs := by
  induction fs generalizing pc j with
  | nil => rfl
  | cons f fs ih =>
    simp only [accepted,Bool.and_eq_true] at h ⊢
    have bounds := h.1
    simp only [check,Address.check,MemoryGuard.check,Bool.and_eq_true,decide_eq_true_eq] at bounds
    have range := bounds.1.2.1.2.2.2
    rw [Address.history writes pc range.1 range.2.1]
    exact ⟨h.1,ih h.2⟩

theorem sequence {lo hi pc j : Nat} {fs : List Fragment} (s : State)
    (h : accepted lo hi s.2 pc j fs) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536) :
    jit pages s fs = some (interpret pages lo hi s pc j fs.length) := by
  induction fs generalizing pc j s with
  | nil => rfl
  | cons f fs ih =>
    simp only [accepted,Bool.and_eq_true] at h
    rw [jit,List.length_cons,interpret,(complete h.1 s.1 s.2 pages hp).2]
    cases eq : reference (Boundary.fetch s.2 pc) pc j s.1 s.2 lo hi pages with
    | retry => rfl
    | done t => exact ih t (retained h.2 (preserved h.1 s.1 s.2 pages hp eq))

#print axioms written
#print axioms readBound
#print axioms equivalent
#print axioms readAfter
#print axioms complete
#print axioms preserved
#print axioms retained
#print axioms sequence
end Transfer
