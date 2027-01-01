-- SPDX-License-Identifier: Apache-2.0
namespace ContextFrame
open Transfer (Memory read write)
open Frame (Bank Word)
open Package (Bytes)

abbrev base := 0x200000
def slot (i : Nat) := base + 8*i
def word (m : Memory) (i : Nat) : Word := BitVec.ofNat 64 (read m (slot i) 8)
def assign (b : Bank) (i : Nat) (v : Word) : Bank := fun j => if j = i then v else b j

-- Straight-line blocks with an empty operand stack at both ends.
-- All memargs use zero offset, with the alignment of the access.
def literal (bytes : Bytes) (n : Nat) :=
  Branches.read (bytes.map Int.ofNat) = some ((n : Int),[])

inductive Moves : Bytes → Memory → Bank → Memory → Bank → Prop where
  | nil (m b) : Moves [] m b m b
  | append {xs ys m b n c p d} (x : Moves xs m b n c) (y : Moves ys n c p d) :
      Moves (xs ++ ys) m b p d
  | load64 {m b addr atBytes i} (address : literal atBytes addr)
      (inside : addr+8 ≤ base+792) (localOK : i < 38) :
      Moves ([65] ++ atBytes ++ [41,3,0,33,i]) m b m
        (assign b i (BitVec.ofNat 64 (read m addr 8)))
  | load32 {m b addr atBytes i} (address : literal atBytes addr)
      (inside : addr+4 ≤ base+792) (localOK : i < 38) :
      Moves ([65] ++ atBytes ++ [53,2,0,33,i]) m b m
        (assign b i (BitVec.ofNat 64 (read m addr 4)))
  | const64 {m b v bytes i} (value : literal bytes v)
      (fits : v < 2^32) (localOK : i < 38) :
      Moves ([66] ++ bytes ++ [33,i]) m b m (assign b i (BitVec.ofNat 64 v))
  | store64 {m b addr atBytes i} (address : literal atBytes addr)
      (inside : addr+8 ≤ base+792) (localOK : i < 38) :
      Moves ([65] ++ atBytes ++ [32,i,55,3,0]) m b (write m addr (b i).toNat 8) b
  | store32 {m b addr atBytes i} (address : literal atBytes addr)
      (inside : addr+4 ≤ base+792) (localOK : i < 38) :
      Moves ([65] ++ atBytes ++ [32,i,62,2,0]) m b (write m addr (b i).toNat 4) b

def imm (n : Nat) := (Branches.encode 5 n).map Int.toNat

theorem immediate (n : Nat) (h : n < 2^32) : literal (imm n) n := by
  unfold literal imm
  rw [RegisterLoop.literal]
  simpa using Branches.roundtrip 4 n [] (by omega)

def loads (n : Nat) : Bytes :=
  (List.range n).flatMap fun i => RegisterLoop.address (8*i) ++ [41,3,0,33,i+1]
def stores (n : Nat) : Bytes :=
  (List.range n).flatMap fun i => RegisterLoop.address (8*i) ++ [32,i+1,55,3,0]

theorem address (n : Nat) : RegisterLoop.address n = [65] ++ imm (base+n) := by
  simp [RegisterLoop.address,imm,base]

def fill (m : Memory) (b : Bank) : Nat → Bank
  | 0 => b
  | n+1 => assign (fill m b n) (n+1) (word m n)

def spill (m : Memory) (b : Bank) : Nat → Memory
  | 0 => m
  | n+1 => write (spill m b n) (slot n) (b (n+1)).toNat 8

theorem registers (n : Nat) (cap : n ≤ 31) (m : Memory) (b : Bank) :
    Moves (loads n) m b m (fill m b n) ∧ Moves (stores n) m b (spill m b n) b := by
  induction n with
  | zero => exact ⟨.nil _ _,.nil _ _⟩
  | succ i ih =>
    have prev := ih (by omega)
    have lit := immediate (slot i) (by unfold slot base; omega)
    have bound : slot i + 8 ≤ base+792 := by unfold slot; omega
    simp only [loads,stores,List.range_succ,List.flatMap_append,List.flatMap_cons,
      List.flatMap_nil,List.append_nil,address,fill,spill]
    exact ⟨.append prev.1 (.load64 lit bound (by omega)),
      .append prev.2 (.store64 lit bound (by omega))⟩

theorem entered (m : Memory) (b : Bank) (n i : Nat) :
    fill m b n i = if 0 < i ∧ i ≤ n then word m (i-1) else b i := by
  induction n with
  | zero => rw [fill,ite_eq_right (by omega)]
  | succ n ih =>
    simp only [fill,assign,ih]
    split
    · subst i; simp
    · simp only [show (0 < i ∧ i ≤ n+1) = (0 < i ∧ i ≤ n) by apply propext; omega]

#print axioms immediate
#print axioms address
#print axioms registers
#print axioms entered
end ContextFrame

namespace ContextFrame
open Transfer (Memory read write)
open Frame (Bank Word)
open Package (Bytes)

def start (m : Memory) (fuel : Word) (pc : Nat) :=
  assign (assign (fill m (fun i => if i = 0 then fuel else 0) 31) 32 (BitVec.ofNat 64 (read m (base+768) 4)))
    37 (BitVec.ofNat 64 pc)

def finish (m : Memory) (b : Bank) :=
  write (write (spill m b 31) (base+768) (b 32).toNat 4) (base+776) (b 37).toNat 8

def prefixCode (pc : Nat) := loads 31 ++
  (RegisterLoop.address 768 ++ [53,2,0,33,32]) ++ ([66] ++ imm pc ++ [33,37])

def suffixCode := stores 31 ++
  (RegisterLoop.address 768 ++ [32,32,62,2,0]) ++
  (RegisterLoop.address 776 ++ [32,37,55,3,0])

theorem prologue (m : Memory) (fuel : Word) (pc : Nat) (h : pc < 2^32) :
    Moves (prefixCode pc) m (fun i => if i = 0 then fuel else 0) m (start m fuel pc) := by
  rw [prefixCode,address]
  exact .append (.append (registers 31 (by decide) _ _).1
    (.load32 (immediate (base+768) (by decide)) (by decide) (by decide)))
    (.const64 (immediate pc h) h (by decide))

theorem epilogue (m : Memory) (b : Bank) :
    Moves suffixCode m b (finish m b) b := by
  rw [suffixCode,address,address]
  exact .append (.append (registers 31 (by decide) _ _).2
    (.store32 (immediate (base+768) (by decide)) (by decide) (by decide)))
    (.store64 (immediate (base+776) (by decide)) (by decide) (by decide))

theorem framing (pc n : Nat) :
    RegisterLoop.entry pc n = prefixCode pc ++ (BranchBytes.guardBytes n).map Int.toNat ∧
    RegisterLoop.finish n = (BranchBytes.lapBytes n).map Int.toNat ++
      suffixCode ++ [32,0,11] := by
  simp only [RegisterLoop.entry,RegisterLoop.finish,prefixCode,suffixCode,loads,stores,imm,
    List.append_assoc,List.cons_append,List.nil_append,and_self]

theorem locals (m : Memory) (fuel : Word) (pc : Nat) :
    start m fuel pc 0 = fuel ∧
    (∀ i < 31, start m fuel pc (i+1) = word m i) ∧
    start m fuel pc 32 = BitVec.ofNat 64 (read m (base+768) 4) ∧
    start m fuel pc 37 = BitVec.ofNat 64 pc := by
  refine ⟨rfl,?_,rfl,rfl⟩
  intro i bound
  simp [start,assign,entered,show i+1 ≠ 37 by omega,show i+1 ≠ 32 by omega,
    show i+1 ≤ 31 by omega]

#print axioms prologue
#print axioms epilogue
#print axioms framing
#print axioms locals
end ContextFrame

namespace ContextFrame
open Transfer (Memory read write)
open Frame (Bank Word)

theorem untouched (m : Memory) (p v n q : Nat) (away : q < p ∨ p+n ≤ q) :
    write m p v n q = m q := by
  rw [Transfer.written]
  unfold Access.store
  exact ite_eq_right (by omega)

theorem separate (m : Memory) (p v n q k : Nat) (away : q+k ≤ p ∨ p+n ≤ q) :
    read (write m p v n) q k = read m q k := by
  induction k generalizing q with
  | zero => rfl
  | succ k ih =>
    simp only [Transfer.read]
    rw [untouched _ _ _ _ _ (by omega),ih _ (by omega)]

theorem outside (m : Memory) (b : Bank) (n p : Nat) (h : p < base ∨ slot n ≤ p) :
    spill m b n p = m p := by
  induction n with
  | zero => rfl
  | succ n ih =>
    unfold slot at *
    rw [spill,untouched _ _ _ _ _ (by unfold slot; omega),ih (by omega)]

theorem saved (m : Memory) (b : Bank) (n i : Nat) (h : i < n) :
    read (spill m b n) (slot i) 8 = (b (i+1)).toNat := by
  induction n with
  | zero => omega
  | succ n ih =>
    rw [spill]
    by_cases eq : i = n
    · subst i
      rw [Transfer.readAfter,Nat.mod_eq_of_lt (show (b (n+1)).toNat < 256^8 from (b (n+1)).isLt)]
    · rw [separate _ _ _ _ _ _ (by unfold slot; omega),ih (by omega)]

theorem reload (m : Memory) (b : Bank) :
    (∀ i < 31, word (finish m b) i = b (i+1)) ∧
    read (finish m b) (base+768) 4 = (b 32).toNat % 2^32 ∧
    read (finish m b) (base+776) 8 = (b 37).toNat := by
  unfold finish
  refine ⟨?_,?_,?_⟩
  · intro i bound
    unfold word
    rw [separate _ _ _ _ _ _ (by unfold slot; omega),
        separate _ _ _ _ _ _ (by unfold slot; omega),saved m b 31 i bound]
    simp
  · rw [separate _ _ _ _ _ _ (by omega),Transfer.readAfter]
  · rw [Transfer.readAfter,Nat.mod_eq_of_lt (show (b 37).toNat < 256^8 from (b 37).isLt)]

-- Includes X31, both vector banks, NZCV padding, the previous saved
-- fuel, the runtime below the context, guest code and guest data.
theorem preserved (m : Memory) (b : Bank) (p : Nat)
    (regs : p < base ∨ base+248 ≤ p)
    (flags : p < base+768 ∨ base+772 ≤ p)
    (pc : p < base+776 ∨ base+784 ≤ p) :
    finish m b p = m p := by
  unfold finish
  rw [untouched _ _ _ _ _ pc, untouched _ _ _ _ _ flags]
  exact outside m b 31 p (by unfold slot; omega)

#print axioms untouched
#print axioms separate
#print axioms outside
#print axioms saved
#print axioms reload
#print axioms preserved
end ContextFrame

namespace ContextFrame
open Transfer (Memory read)
open Frame (Bank Word)
open MemoryLoop

theorem privateBytes {lo hi : Nat} {m t : Memory} (steps : Address.Stores lo hi m t)
    (p : Nat) (low : p < 0x400000) : t p = m p := by
  induction steps with
  | empty => rfl
  | append _ h hp _ pass ih =>
    rw [Address.execute h _ _ hp] at pass
    split at pass
    · rename_i ok
      have safe := ok.1
      unfold Access.guardOK at safe
      cases pass
      unfold Access.store
      rw [ite_eq_right (by omega)]
      exact ih
    · simp at pass

def bank (b : Bank) : Bank := fun i => if i < 31 then b (i+1) else 0

-- Interface between the register-level body and the spill. Scratch
-- locals are irrelevant to the suffix and may have arbitrary values.
def output (b : Bank) (out : Exit) : Bank := fun i =>
  if i = 0 then BitVec.ofNat 64 out.left else
  if i = 32 then b 32 else
  if i = 37 then BitVec.ofNat 64 out.dest else out.state.1 (i-1)

theorem complete {pc : Nat} {old : Memory} {fs : Fragments} {image : Package.Bytes}
    (ok : check pc old fs image) (fit : pc < 2^32) (pages : BitVec 32)
    (hp : 64 ≤ pages.toNat ∧ pages.toNat ≤ 65536)
    (m : Memory) (fuel : Word)
    (hit : TraceCache.matchesImage (TraceCache.snapshot old (sites pc fs)) m) :
    let b := start m fuel pc
    let n := fs.length+1
    let out := cold pages pc (limit pc fs) fs.length (fuel.toNat/n) fuel.toNat (bank b,m)
    let exitBank := output b out
    let after := finish out.state.2 exitBank
    image = TraceModule.envelope ((prefixCode pc ++ (BranchBytes.guardBytes n).map Int.toNat) ++
      (bodies fs).flatten ++ ((BranchBytes.lapBytes n).map Int.toNat ++ suffixCode ++ [32,0,11])) ∧
    Moves (prefixCode pc) m (fun i => if i = 0 then fuel else 0) m b ∧
    (∀ i < 31, bank b i = word m i) ∧
    Runs pc fs pages fuel (bank b,m) out ∧
    Trace.Run n fuel.toNat out.left (fuel.toNat-out.left) ∧
    Moves suffixCode out.state.2 exitBank after exitBank ∧
    exitBank 0 = BitVec.ofNat 64 out.left ∧
    (∀ i < 31, word after i = out.state.1 i) ∧
    read after (base+768) 4 = read m (base+768) 4 ∧
    read after (base+776) 8 = out.dest % 2^64 ∧
    (∀ p, 0x400000 ≤ p → after p = out.state.2 p) ∧
    (∀ p, p < 0x400000 → (p < base ∨ base+248 ≤ p) →
      (p < base+768 ∨ base+772 ≤ p) → (p < base+776 ∨ base+784 ≤ p) → after p = m p) := by
  intro b n out exitBank after
  let s : TraceCache.State := ⟨m,pc,⟨bank b,⟨read m (base+768) 4 % 16,by omega⟩,pages.toNat⟩⟩
  obtain ⟨bytes,_,run,_,writes,cost⟩ := verified ok pages hp s fuel hit 0
  obtain ⟨xs,flags,dest⟩ := reload out.state.2 exitBank
  rw [(framing pc n).1,(framing pc n).2] at bytes
  refine ⟨bytes,prologue m fuel pc fit,?_,run,cost,epilogue _ _,rfl,?_,?_,?_,?_,?_⟩
  · intro i h
    exact (ite_eq_left h).trans ((locals m fuel pc).2.1 i h)
  · intro i h
    rw [xs i h]
    simp [exitBank,output,show i+1 ≠ 32 by omega,show i+1 ≠ 37 by omega]
  · rw [flags]
    change (start m fuel pc 32).toNat % 2^32 = _
    have bound : read m (base+768) 4 < 2^32 := Transfer.readBound m _ 4
    rw [(locals m fuel pc).2.2.1,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega),
      Nat.mod_eq_of_lt (by omega)]
  · rw [dest]
    rfl
  · intro p h
    exact preserved _ _ _ (by unfold base; omega) (by unfold base; omega) (by unfold base; omega)
  · intro p h r f d
    exact (preserved _ _ _ r f d).trans (privateBytes writes p h)

#print axioms privateBytes
#print axioms complete
end ContextFrame
