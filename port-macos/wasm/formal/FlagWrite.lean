-- SPDX-License-Identifier: Apache-2.0
-- Stack semantics for the arithmetic fragments that write local 32.
-- Keep flags distinct from the integer bank (whose index 0 holds fuel).
namespace FlagWrite
open Frame (Bank Word)
open Package (Bytes)

abbrev State := Bank × Fin 16

def enter (s : State) (fuel : Word) : State := (Frame.enter s.1 fuel,s.2)
def commit (old ls : State) : State := (Frame.commit old.1 ls.1,ls.2)
def recharge (ls : State) (left : Word) : State := (RegisterLoop.recharge ls.1 left,ls.2)

inductive Op where
  | add | sub | band

inductive Operand where
  | reg (k : Fin 32)
  | imm (n : Fin 16777216)

structure Inst where
  op : Op
  d : Fin 32
  n : Fin 32
  rhs : Operand

def field (x : Nat) : Fin 32 := ⟨x%32,Nat.mod_lt _ (by decide)⟩

def immediate (w : Nat) : Fin 16777216 :=
  let n := w/1024%4096
  ⟨if w/2^22%2 = 1 then n*4096 else n, by split <;> unfold n <;> omega⟩

def decodeFlag (w : Nat) : Option Inst :=
  let tag := w/2^24
  let d := field w
  let n := field (w/32)
  if tag = 0xb1 ∨ tag = 0xf1 then
    some ⟨if tag = 0xb1 then .add else .sub,d,n,.imm (immediate w)⟩
  else if w/2^21%8 = 0 ∧ w/1024%64 = 0 then
    let b := Operand.reg (field (w/65536))
    match tag with
    | 0xab => some ⟨.add,d,n,b⟩
    | 0xeb => some ⟨.sub,d,n,b⟩
    | 0xea => some ⟨.band,d,n,b⟩
    | _ => none
  else none

def source (k : Fin 32) : Bytes := if k.val = 31 then [66,0] else [32,k.val+1]

def operandBytes : Operand → Bytes
  | .reg k => source k
  | .imm n => 66 :: (Branches.encode 5 n.val).map Int.toNat

theorem immediateRead (n : Fin 16777216) (tail : List Int) :
    Branches.read (((operandBytes (.imm n)).drop 1).map Int.ofNat ++ tail) =
      some ((n.val : Int),tail) := by
  simp only [operandBytes,List.drop_succ_cons,List.drop_zero,RegisterLoop.literal]
  exact Branches.roundtrip 4 _ _ (by omega)

def nz : Bytes := [32,35,66,60,136,66,8,131,32,35,80,173,66,2,134,132]

def readLocal (ls : Bank) (r : Nat) : Word := if r = 31 then 0 else ls (r+1)

def value (read : Nat → Word) : Operand → Word
  | .reg k => read k.val
  | .imm n => BitVec.ofNat 64 n.val

def packed (w : Word) : Fin 16 := ⟨w.toNat % 16,Nat.mod_lt _ (by decide)⟩

def reference (op : Op) (a b : Word) : Word × Word :=
  match op with
  | .add => Flags.interp false a b
  | .sub => Flags.interp true a b
  | .band =>
    let r := a &&& b
    (r,(if r.msb then 8 else 0) ||| (if r = 0 then 4 else 0))

def compiled (op : Op) (a b : Word) : Word × Word :=
  match op with
  | .add => (a+b,Flags.jit false a b)
  | .sub => (a-b,Flags.jit true a b)
  | .band =>
    let r := a &&& b
    (r,(r >>> 60 &&& 8#64) ||| (if r = 0 then 4 else 0))

theorem flags (op : Op) (a b : Word) : compiled op a b = reference op a b := by
  cases op with
  | add => exact (Flags.refinement false a b).1.symm
  | sub => exact (Flags.refinement true a b).1.symm
  | band => simp [compiled,reference,Flags.negative]

theorem fits (op : Op) (a b : Word) : (compiled op a b).2.toNat < 16 := by
  have fit (sub : Bool) : (Flags.jit sub a b).toNat < 16 := by
    rw [Flags.exact_flags]
    unfold Flags.spec
    dsimp only
    repeat' first | decide | split
  cases op with
  | add => exact fit false
  | sub => exact fit true
  | band =>
    simp only [compiled,Flags.negative]
    repeat' first | decide | split

-- The temporary locals A, B and R occupy 33, 34 and 35. The following
-- evaluator reads the actual flag expression, including comparison widths.
inductive Slot where
  | wide (v : Word)
  | bit (v : Bool)
open Slot

def evalFlags (a b r : Word) : Bytes → List Slot → Option (List Slot)
  | [],s => some s
  | 32::33::cs,s => evalFlags a b r cs (wide a::s)
  | 32::34::cs,s => evalFlags a b r cs (wide b::s)
  | 32::35::cs,s => evalFlags a b r cs (wide r::s)
  | 66::k::cs,s => if k < 64 then evalFlags a b r cs (wide (BitVec.ofNat 64 k)::s) else none
  | 80::cs,wide x::s => evalFlags a b r cs (bit (decide (x = 0))::s)
  | 84::cs,wide y::wide x::s => evalFlags a b r cs (bit (x.ult y)::s)
  | 90::cs,wide y::wide x::s => evalFlags a b r cs (bit (!x.ult y)::s)
  | 173::cs,bit v::s => evalFlags a b r cs (wide (if v then 1 else 0)::s)
  | 131::cs,wide y::wide x::s => evalFlags a b r cs (wide (x &&& y)::s)
  | 132::cs,wide y::wide x::s => evalFlags a b r cs (wide (x ||| y)::s)
  | 133::cs,wide y::wide x::s => evalFlags a b r cs (wide (x ^^^ y)::s)
  | 134::cs,wide y::wide x::s => evalFlags a b r cs (wide (x <<< (y.toNat%64))::s)
  | 136::cs,wide y::wide x::s => evalFlags a b r cs (wide (x >>> (y.toNat%64))::s)
  | _,_ => none

def expression (op : Op) : Bytes :=
  match op with
  | .band => nz
  | op =>
    let sub := match op with | .sub => true | _ => false
    nz ++ (if sub then [32,33,32,34,90] else [32,35,32,33,84]) ++
      [173,66,1,134,132,32,33,32,35,133,32,34,32,if sub then 33 else 35,133,131,66,63,136,132]

theorem expressionRun (op : Op) (a b : Word) (s : List Slot) :
    evalFlags a b (compiled op a b).1 (expression op) s =
      some (wide (compiled op a b).2 :: s) := by
  cases op <;>
    simp [expression,nz,evalFlags,compiled,Flags.jit,BitVec.toNat_ofNat] <;>
    repeat' first | rfl | split

-- Source pushes and the three local.set instructions before the flag
-- expression. The AND template needs only R.
inductive Push (ls : Bank) : Bytes → Word → Prop where
  | get {k : Nat} (lo : 0 < k) (hi : k < 32) : Push ls [32,k] (ls k)
  | literal {cs : Bytes} {n : Nat}
      (read : Branches.read (cs.map Int.ofNat) = some ((n : Int),[]))
      (small : n < 2^24) : Push ls (66::cs) (BitVec.ofNat 64 n)

theorem readSource (ls : Bank) (k : Fin 32) : Push ls (source k) (readLocal ls k.val) := by
  unfold source readLocal
  split
  · exact .literal (n:=0) (by decide) (by decide)
  · exact .get (by omega) (by omega)

theorem readOperand (ls : Bank) (rhs : Operand) :
    Push ls (operandBytes rhs) (value (readLocal ls) rhs) := by
  cases rhs with
  | reg k => exact readSource ls k
  | imm n =>
    have read := immediateRead n []
    rw [List.append_nil] at read
    exact .literal read n.isLt

inductive Prepare (ls : Bank) (oldA oldB : Word) : Bytes → Word → Word → Word → Prop where
  | arithmetic {x y a b} (lhs : Push ls x a) (rhs : Push ls y b) (sub : Bool) :
      Prepare ls oldA oldB (x ++ [33,33] ++ y ++ [33,34,32,33,32,34,if sub then 125 else 124,33,35])
        a b (if sub then a-b else a+b)
  | band {x y a b} (lhs : Push ls x a) (rhs : Push ls y b) :
      Prepare ls oldA oldB (x ++ y ++ [131,33,35]) oldA oldB (a &&& b)

def start (i : Inst) : Bytes :=
  let a := source i.n
  let b := operandBytes i.rhs
  match i.op with
  | .band => a ++ b ++ [131,33,35]
  | op =>
    let sub := match op with | .sub => true | _ => false
    a ++ [33,33] ++ b ++ [33,34,32,33,32,34,if sub then 125 else 124,33,35]

def store (d : Fin 32) : Bytes := if d.val = 31 then [] else [32,35,33,d.val+1]

def bytes (i : Inst) : Bytes := start i ++ expression i.op ++ [33,32] ++ store i.d

def guestStep (i : Inst) (s : State) : State :=
  let read := Frame.operand s.1
  let result := reference i.op (read i.n.val) (value read i.rhs)
  (fun off => if i.d.val ≠ 31 ∧ off = 8*i.d.val then result.1 else s.1 off,
   packed result.2)

def localStep (i : Inst) (ls : State) : State :=
  let read := readLocal ls.1
  let result := compiled i.op (read i.n.val) (value read i.rhs)
  (fun k => if i.d.val ≠ 31 ∧ k = i.d.val+1 then result.1 else ls.1 k,
   packed result.2)

theorem one (i : Inst) (s : State) (fuel : Word) :
    localStep i (enter s fuel) = enter (guestStep i s) fuel := by
  have same : readLocal (Frame.enter s.1 fuel) = Frame.operand s.1 := by
    funext k
    simp [readLocal,Frame.enter,Frame.operand,Nat.mul_comm]
  simp only [localStep,enter,same,flags,guestStep]
  refine Prod.ext ?_ rfl
  funext k
  by_cases z : k = 0
  · simp [Frame.enter,z]
  · simp [Frame.enter,z,show ((k-1)*8 = 8*i.d.val) ↔ k = i.d.val+1 by omega]

#print axioms immediateRead
#print axioms flags
#print axioms fits
#print axioms one
end FlagWrite

namespace FlagWrite
open Frame (Bank Word)
open Package (Bytes)

abbrev Arithmetic := Registers.Inst ⊕ Inst

def decode (w : Nat) : Option Arithmetic :=
  match Registers.decode w with
  | some i => some (.inl i)
  | none => (decodeFlag w).map Sum.inr

def lower : Arithmetic → Bytes
  | .inl i => Registers.encode (Registers.emit i)
  | .inr i => bytes i

def step (s : State) : Arithmetic → State
  | .inl i => (Registers.step s.1 i,s.2)
  | .inr i => guestStep i s

inductive Save (ls : Bank) (result : Word) : Bytes → Bank → Prop where
  | discard : Save ls result [] ls
  | write (k : Nat) (lo : 0 < k) (hi : k < 32) :
      Save ls result [32,35,33,k] (fun j => if j = k then result else ls j)

theorem save (ls : Bank) (d : Fin 32) (r : Word) :
    Save ls r (store d) (fun k => if d.val ≠ 31 ∧ k = d.val+1 then r else ls k) := by
  by_cases h : d.val = 31
  · simp [store,h]
    exact .discard
  · simp [store,h]
    exact .write _ (by omega) (by omega)

inductive Runs (stack : RegisterStack.Stack) : Bytes → State → State → Prop where
  | plain {code ls next f} (run : RegisterStack.Runs code ls stack next stack) :
      Runs stack code (ls,f) (next,f)
  | update {ls : State} {pre expr post r bits out}
      (eval : ∀ oldA oldB, ∃ a b, Prepare ls.1 oldA oldB pre a b r ∧
        evalFlags a b r expr (stack.map Slot.wide) =
          some (Slot.wide bits :: stack.map Slot.wide))
      (small : bits.toNat < 16) (saveResult : Save ls.1 r post out) :
      Runs stack (pre ++ expr ++ [33,32] ++ post) ls (out,packed bits)

theorem flagRun (i : Inst) (ls : State) (stack : RegisterStack.Stack) :
    Runs stack (bytes i) ls (localStep i ls) := by
  have lhs := readSource ls.1 i.n
  have rhs := readOperand ls.1 i.rhs
  let a := readLocal ls.1 i.n.val
  let b := value (readLocal ls.1) i.rhs
  refine .update ?_ (fits i.op a b) (save ls.1 i.d (compiled i.op a b).1)
  intro oldA oldB
  cases i with
  | mk op d n right =>
    cases op with
    | add => exact ⟨a,b,.arithmetic lhs rhs false,expressionRun .add a b _⟩
    | sub => exact ⟨a,b,.arithmetic lhs rhs true,expressionRun .sub a b _⟩
    | band =>
      refine ⟨oldA,oldB,.band lhs rhs,?_⟩
      exact expressionRun .band a b _

theorem arithmetic {w : Nat} {i : Arithmetic} (ok : decode w = some i)
    (mem : State) (fuel : Word) (stack : RegisterStack.Stack) :
    Runs stack (lower i) (enter mem fuel) (enter (step mem i) fuel) ∧
    ∀ off, 248 ≤ off ∨ off%8 ≠ 0 → (step mem i).1 off = mem.1 off := by
  unfold decode at ok
  cases h : Registers.decode w with
  | some a =>
    rw [h] at ok
    cases Option.some.inj ok
    have law := Registers.fields [w] [a] (by simp [h])
    have run := RegisterStack.body [a] mem.1 fuel stack law
    simp only [List.flatMap_cons,List.flatMap_nil,List.append_nil,List.foldl_cons,List.foldl_nil] at run
    refine ⟨.plain run,?_⟩
    intro off outside
    have d := (law a (by simp)).1
    simp [step,Registers.step,show ¬(a.d ≠ 31 ∧ off = 8*a.d) by omega]
  | none =>
    cases g : decodeFlag w with
    | none => simp [h,g] at ok
    | some a =>
      simp [h,g] at ok
      subst i
      refine ⟨?_,?_⟩
      · rw [step,← one]
        exact flagRun a _ _
      · intro off outside
        simp [step,guestStep,show ¬(a.d.val ≠ 31 ∧ off = 8*a.d.val) by omega]

#print axioms expressionRun
#print axioms save
#print axioms flagRun
#print axioms arithmetic
end FlagWrite
