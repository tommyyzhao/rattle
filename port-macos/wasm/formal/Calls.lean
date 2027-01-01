-- SPDX-License-Identifier: Apache-2.0
-- Linked integer calls. A path certificate is a list of byte offsets and
-- words. Check the next PC at every step, including indirect branches.
namespace Calls
open Flags
abbrev Path := List (Nat × Nat)
abbrev Bank := Nat → W
abbrev Cells := W → W

structure State where
  pc : W
  regs : Bank
  mem : Cells
  lhs : W := 0
  rhs : W := 0

def put (s : State) (d : Nat) (x : W) : State :=
  { s with regs := fun r => if r = d ∧ r ≠ 31 then x else s.regs r }

def store (s : State) (p v : W) : State :=
  { s with mem := fun q => if p = q then v else s.mem q }

def base : W := 0x400000
def stack : W := 0x4000000

def start (entry : Nat) (a b fp ret : W) (memory : Cells) : State :=
  ⟨base + BitVec.ofNat 64 entry,
   fun r => match r with
     | 4 => stack
     | 5 => fp
     | 6 => b
     | 7 => a
     | _ => 0,
   fun p => if p = stack then ret else memory p, 0, 0⟩

def executable (addr : W) : Prop := 0x200000 ≤ addr.toNat ∧ addr.toNat < 0x8000000
instance (addr : W) : Decidable (executable addr) := by unfold executable; infer_instance

def step (w : Nat) (s : State) : Option State :=
  let x := s.regs
  let d := w%32
  let n := w/32%32
  let m := w/65536%32
  let next := {s with pc := s.pc+4}
  let slot := x n - BitVec.ofNat 64 (512 - w/4096%512)
  match w with
  | 0xf81f8085 | 0xf81e80a0 | 0xf81e00a0 | 0xf81d80a0 | 0xf81d00a0 =>
    some (store next slot (x d))
  | 0xf85e80a0 | 0xf85e00b1 | 0xf85e00a0 | 0xf85d80a0 | 0xf85d00a0 |
    0xf85e80a7 | 0xf85e00a6 => some (put next d (s.mem slot))
  | 0x928000f0 | 0x92800bf0 | 0x92800df0 =>
    some (put next d (~~~(BitVec.ofNat 64 (w/32%65536))))
  | 0x8b100085 | 0x8b1000a0 | 0x8b1000a4 => some (put next d (x n + x m))
  | 0xaa0f03f1 | 0xaa0003e4 | 0xaa0703e0 | 0xaa0603e0 => some (put next d (x m))
  | 0xeb110000 => some {put next d (x n - x m) with lhs := x n, rhs := x m}
  | 0x9b117c00 => some (put next d (x n * x m))
  | 0xeb11001f => some {next with lhs := x n, rhs := x m}
  | 0x540000ca | 0x540000c1 =>
    let taken := if w%16 = 10 then decide (s.rhs.toInt ≤ s.lhs.toInt) else s.lhs != s.rhs
    some (if taken then {s with pc := s.pc + BitVec.ofNat 64 (w/32%524288*4)} else next)
  | 0x1400000c | 0x14000007 | 0x17fec7ee | 0x17fec7ea =>
    some {s with pc := s.pc + BitVec.ofInt 64 (Branches.displacement w 26)}
  | 0x100000d0 => some (put next d (s.pc + BitVec.ofNat 64 (w/32%524288*4)))
  | 0xf81f8c90 => some (store (put next n (x n-8)) (x n-8) (x d))
  | 0xd2800110 | 0xd2800011 => some (put next d (BitVec.ofNat 64 (w/32%65536)))
  | 0xf84000a5 => some (put next d (s.mem (x n)))
  | 0xf8408490 => some (put (put next d (s.mem (x n))) n (x n+8))
  | 0xd61f0200 => if executable (x n) then some {s with pc := x n} else none
  | 0x9a9f27f1 => some (put next d (if s.lhs.ult s.rhs then 1 else 0))
  | 0xb3401e20 => some (put next d ((x d &&& ~~~255#64) ||| (x n &&& 255#64)))
  | 0xd3401c00 => some (put next d (x n &&& 255#64))
  | _ => none

def run : Path → State → Option State
  | [], s => some s
  | (p,w)::ps, s =>
    if s.pc = base + BitVec.ofNat 64 p then
      match step w s with
      | some t => run ps t
      | none => none
    else none

def observe (q : W) (s : State) := (s.regs 0, s.pc, s.regs 4, s.regs 5, s.mem stack, s.mem q)

def difference : Path := [
  (512000,0xf81f8085), (512004,0x928000f0), (512008,0x8b100085), (512012,0x92800bf0),
  (512016,0x8b1000a0), (512020,0xaa0f03f1), (512024,0xeb11001f), (512028,0x540000ca),
  (512052,0xaa0003e4), (512056,0xaa0703e0), (512060,0xf81e80a0), (512064,0xaa0603e0),
  (512068,0xf81e00a0), (512072,0xf85e80a7), (512076,0xf85e00a6), (512080,0x100000d0),
  (512084,0xf81f8c90), (512088,0x17fec7ee), (192528,0xf81f8085), (192532,0x928000f0),
  (192536,0x8b100085), (192540,0x92800bf0), (192544,0x8b1000a0), (192548,0xaa0f03f1),
  (192552,0xeb11001f), (192556,0x540000ca), (192580,0xaa0003e4), (192584,0xaa0703e0),
  (192588,0xf81e80a0), (192592,0xaa0603e0), (192596,0xf81e00a0), (192600,0xf85e80a0),
  (192604,0xf85e00b1), (192608,0xeb110000), (192612,0xf81d80a0), (192616,0xf85d80a0),
  (192620,0xd2800110), (192624,0x8b1000a4), (192628,0xf84000a5), (192632,0xf8408490),
  (192636,0xd61f0200), (512104,0xf81d80a0), (512108,0xf85d80a0), (512112,0xd2800110),
  (512116,0x8b1000a4), (512120,0xf84000a5), (512124,0xf8408490), (512128,0xd61f0200)]

def product : Path := [
  (512160,0xf81f8085), (512164,0x928000f0), (512168,0x8b100085), (512172,0x92800bf0),
  (512176,0x8b1000a0), (512180,0xaa0f03f1), (512184,0xeb11001f), (512188,0x540000ca),
  (512212,0xaa0003e4), (512216,0xaa0703e0), (512220,0xf81e80a0), (512224,0xaa0603e0),
  (512228,0xf81e00a0), (512232,0xf85e80a7), (512236,0xf85e00a6), (512240,0x100000d0),
  (512244,0xf81f8c90), (512248,0x17fec7ea), (192672,0xf81f8085), (192676,0x928000f0),
  (192680,0x8b100085), (192684,0x92800bf0), (192688,0x8b1000a0), (192692,0xaa0f03f1),
  (192696,0xeb11001f), (192700,0x540000ca), (192724,0xaa0003e4), (192728,0xaa0703e0),
  (192732,0xf81e80a0), (192736,0xaa0603e0), (192740,0xf81e00a0), (192744,0xf85e80a0),
  (192748,0xf85e00b1), (192752,0x9b117c00), (192756,0xf81d80a0), (192760,0xf85d80a0),
  (192764,0xd2800110), (192768,0x8b1000a4), (192772,0xf84000a5), (192776,0xf8408490),
  (192780,0xd61f0200), (512264,0xf81d80a0), (512268,0xf85d80a0), (512272,0xd2800110),
  (512276,0x8b1000a4), (512280,0xf84000a5), (512284,0xf8408490), (512288,0xd61f0200)]

def left : Path := [
  (512320,0xf81f8085), (512324,0x928000f0), (512328,0x8b100085), (512332,0x92800df0),
  (512336,0x8b1000a0), (512340,0xaa0f03f1), (512344,0xeb11001f), (512348,0x540000ca),
  (512372,0xaa0003e4), (512376,0xaa0703e0), (512380,0xf81e80a0), (512384,0xaa0603e0),
  (512388,0xf81e00a0), (512392,0xf85e80a0), (512396,0xf85e00b1), (512400,0xeb11001f),
  (512404,0x9a9f27f1), (512408,0xb3401e20), (512412,0xd3401c00), (512416,0xf81d00a0),
  (512420,0xf85d00a0), (512424,0xd2800011), (512428,0xeb11001f), (512432,0x540000c1),
  (512436,0x1400000c), (512484,0xf85e80a0), (512488,0xf81d80a0), (512492,0xf85d80a0),
  (512496,0xd2800110), (512500,0x8b1000a4), (512504,0xf84000a5), (512508,0xf8408490),
  (512512,0xd61f0200)]

def right : Path := [
  (512320,0xf81f8085), (512324,0x928000f0), (512328,0x8b100085), (512332,0x92800df0),
  (512336,0x8b1000a0), (512340,0xaa0f03f1), (512344,0xeb11001f), (512348,0x540000ca),
  (512372,0xaa0003e4), (512376,0xaa0703e0), (512380,0xf81e80a0), (512384,0xaa0603e0),
  (512388,0xf81e00a0), (512392,0xf85e80a0), (512396,0xf85e00b1), (512400,0xeb11001f),
  (512404,0x9a9f27f1), (512408,0xb3401e20), (512412,0xd3401c00), (512416,0xf81d00a0),
  (512420,0xf85d00a0), (512424,0xd2800011), (512428,0xeb11001f), (512432,0x540000c1),
  (512456,0xf85e00a0), (512460,0xf81d80a0), (512464,0x14000007), (512492,0xf85d80a0),
  (512496,0xd2800110), (512500,0x8b1000a4), (512504,0xf84000a5), (512508,0xf8408490),
  (512512,0xd61f0200)]

def call (path : Path) (entry : Nat) (a b fp ret : W) (mem : Cells) (q : W) :=
  (run path (start entry a b fp ret mem)).map (observe q)

set_option maxRecDepth 4096
set_option maxHeartbeats 1000000

-- Distances below the incoming stack pointer. Slot zero contains the
-- return address, initialized separately and checked by observe.
def scratch : List W := [8,32,40,48,56,112,120,144,152,160]
def outside (q : W) : Prop := q ≠ stack ∧ q ∉ scratch.map (fun off => stack-off)

theorem subtract (a b fp ret : W) (mem : Cells) (q : W)
    (safe : executable ret) (out : outside q) :
    call difference 512000 a b fp ret mem q = some (a-b,ret,stack+8,fp,ret,mem q) := by
  unfold executable at safe
  simp [outside, scratch, stack] at out
  simp [call, difference, start, step, run, put, store, observe, base, stack, Branches.displacement, executable, safe] <;> grind

theorem multiply (a b fp ret : W) (mem : Cells) (q : W)
    (safe : executable ret) (out : outside q) :
    call product 512160 a b fp ret mem q = some (a*b,ret,stack+8,fp,ret,mem q) := by
  unfold executable at safe
  simp [outside, scratch, stack] at out
  simp [call, product, start, step, run, put, store, observe, base, stack, Branches.displacement, executable, safe] <;> grind

theorem select (a b fp ret : W) (mem : Cells) (q : W)
    (safe : executable ret) (out : outside q) :
    call (if a.ult b then right else left) 512320 a b fp ret mem q =
      some ((if a.toNat < b.toNat then b else a),ret,stack+8,fp,ret,mem q) := by
  unfold executable at safe
  simp [outside, scratch, stack] at out
  by_cases lt : a.toNat < b.toNat
  · have h : a.ult b = true := BitVec.ult_iff_toNat_lt.mpr lt
    have low := Selection.masked a 1
    simp at low
    simp [call, right, start, step, run, put, store, observe, base, stack, Branches.displacement, lt, h, low, executable, safe] <;> grind
  · have h : a.ult b = false := by simp [BitVec.ult,lt]
    have low := Selection.masked a 0
    simp at low
    simp [call, left, start, step, run, put, store, observe, base, stack, Branches.displacement, lt, h, low, executable, safe] <;> grind

#print axioms subtract
#print axioms multiply
#print axioms select
end Calls

namespace Calls
open Flags Replay Boundary

inductive Function where
  | sub | mul | larger

def path (a b : W) : Function → Path
  | .sub => difference
  | .mul => product
  | .larger => if a.ult b then right else left

def entry : Function → Nat
  | .sub => 512000
  | .mul => 512160
  | .larger => 512320

def specification (a b : W) : Function → W
  | .sub => a-b
  | .mul => a*b
  | .larger => if a.toNat < b.toNat then b else a

-- Arithmetic contracts of the pinned wordmath source. BitVec subtraction
-- and multiplication wrap uniformly, including underflow and high products.
def contract (a b : Nat) : Function → Nat
  | .sub => (a + 2^64 - b) % 2^64
  | .mul => (a*b) % 2^64
  | .larger => max a b

theorem value (a b : W) (f : Function) :
    (specification a b f).toNat = contract a.toNat b.toNat f := by
  cases f with
  | sub =>
    have hb := b.isLt
    simp [specification, contract, BitVec.toNat_sub, Nat.add_comm]
    omega
  | mul => simp [specification, contract, BitVec.toNat_mul]
  | larger =>
    simp only [specification, contract]
    split <;> omega

-- The ELF reader checks these offsets against the linked image, including
-- the noncontiguous helper calls. The certificates supply only addresses
-- to the run below. Every instruction is fetched from initialized memory.
def matchesImage (file : Package.Bytes) (limit : Nat) : Prop :=
  ∀ (p : Path), p ∈ [difference, product, left, right] →
    ∀ row ∈ p, row.1 + 4 ≤ limit ∧ fileWord file row.1 = row.2

def readPath (mem : Nat → Nat) (p : Path) :=
  p.map fun row => (row.1, fetch mem (Package.base+row.1))

theorem loaded {record : Record} {root runtime : Package.Bytes}
    {files : List (Package.Bytes × Package.Bytes)} {bodies object : Pass}
    {link : Package.Bytes → Package.Bytes} {endOffset : Nat}
    (cold : matchesBuild record root files bodies object link)
    (bounds : endOffset ≤ record.elf.length)
    (check : accepts runtime record.wasm (record.elf.take endOffset))
    (linked : matchesImage record.elf endOffset) :
    ∃ mem, Package.init runtime record.wasm (fun _ => 0) = some mem ∧
      ∀ (f : Function) (a b fp ret : W) (cells : Cells) (q : W),
        executable ret → outside q →
        call (readPath mem (path a b f)) (entry f) a b fp ret cells q =
          some (specification a b f,ret,stack+8,fp,ret,cells q) := by
  obtain ⟨mem, init, read⟩ := instructions cold bounds check
  refine ⟨mem, init, ?_⟩
  intro f a b fp ret cells q safe out
  have member : path a b f ∈ [difference, product, left, right] := by
    cases f <;> by_cases h : a.ult b <;> simp [path, h]
  have eq : readPath mem (path a b f) = path a b f := by
    unfold readPath
    conv => rhs; rw [← List.map_id (path a b f)]
    apply List.map_congr_left
    intro row hr
    obtain ⟨fit,word⟩ := linked _ member row hr
    have actual := read row.1 1 0 fit (by decide)
    simp only [Nat.mul_zero, Nat.add_zero, ← cold.2.2.2.2, word] at actual
    simp [actual]
  rw [eq]
  cases f
  · exact subtract a b fp ret cells q safe out
  · exact multiply a b fp ret cells q safe out
  · exact select a b fp ret cells q safe out

-- The JIT guards an indirect return against its recorded successor.
-- With a different caller it must retry BR itself. There is one more
-- instruction in the trace, the synthetic branch back to the entry.
theorem retry (s : State) (target : W) (n : Nat)
    (different : s.regs 16 ≠ target) (safe : executable (s.regs 16)) :
    (s.regs 16 != target) = true ∧
    Trace.Run (n+2) (n+2) 2 n ∧
    step 0xd61f0200 s = some {s with pc := s.regs 16} := by
  refine ⟨by simp [different], ?_, ?_⟩
  · have run := (Access.retry (n+2) (n+2) n (by omega) (by omega)).1
    simpa using run
  · simp [step,safe]

#print axioms value
#print axioms loaded
#print axioms retry
end Calls
