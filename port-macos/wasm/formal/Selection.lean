-- SPDX-License-Identifier: Apache-2.0
-- Concatenated after Flags.lean. Baseline wordmath::larger, words 14..43
-- after the successful stack probe and before the return sequence.
namespace Selection
open Flags

def code : List Nat := [
  0xaa0703e0, 0xf81e80a0, 0xaa0603e0, 0xf81e00a0, 0xf85e80a0, 0xf85e00b1,
  0xeb11001f, 0x9a9f27f1, 0xb3401e20, 0xd3401c00, 0xf81d00a0, 0xf85d00a0,
  0xd2800011, 0xeb11001f, 0x540000c1, 0x1400000c, 0x98000071, 0x8b110210,
  0xd61f0200, 0x0000001c, 0xf85e00a0, 0xf81d80a0, 0x14000007, 0x98000071,
  0x8b110210, 0xd61f0200, 0x00000008, 0xf85e80a0, 0xf81d80a0, 0xf85d80a0]

-- FP-relative 8-byte cells, indexed by distance below FP. Valid,
-- disjoint stack cells and no concurrent writer are preconditions.
structure State where
  x0 : W
  x17 : W
  stack : Nat → W
  carry : Bool
  zero : Bool

def put (s : State) (off : Nat) : State :=
  {s with stack := fun i => if i = off then s.x0 else s.stack i}

-- Projection of SUBS onto the two flags read by CSINC and B.NE.
def cmp (s : State) : State :=
  {s with carry := !(s.x0.ult s.x17), zero := (s.x0 - s.x17 == 0)}

-- Only the indicated unscaled negative-offset loads/stores and forward
-- branches are interpreted. An unknown word on an executed path fails.
def run (a b : W) : Nat → List Nat → State → Option State
  | _, [], s => some s
  | 0, _::_, _ => none
  | n+1, w::ws, s =>
    let off := 512 - w/4096%512
    match w with
    | 0xaa0703e0 => run a b n ws {s with x0 := a}
    | 0xaa0603e0 => run a b n ws {s with x0 := b}
    | 0xf81e80a0 | 0xf81e00a0 | 0xf81d00a0 | 0xf81d80a0 =>
        run a b n ws (put s off)
    | 0xf85e80a0 | 0xf85d00a0 | 0xf85e00a0 | 0xf85d80a0 =>
        run a b n ws {s with x0 := s.stack off}
    | 0xf85e00b1 => run a b n ws {s with x17 := s.stack off}
    | 0xeb11001f => run a b n ws (cmp s)
    | 0x9a9f27f1 => run a b n ws {s with x17 := if s.carry then 0 else 1}
    | 0xb3401e20 =>
        run a b n ws {s with x0 := (s.x0 &&& ~~~255#64) ||| (s.x17 &&& 255#64)}
    | 0xd3401c00 => run a b n ws {s with x0 := s.x0 &&& 255#64}
    | 0xd2800011 => run a b n ws {s with x17 := 0}
    | 0x540000c1 => run a b n (if s.zero then ws else ws.drop (w/32%524288-1)) s
    | 0x1400000c | 0x14000007 => run a b n (ws.drop (w%67108864-1)) s
    | _ => none

theorem masked (x y : W) :
    (((x &&& ~~~255#64) ||| (y &&& 255#64)) &&& 255#64) = y &&& 255#64 := by
  ext i hi
  simp only [BitVec.getElem_and,BitVec.getElem_or,BitVec.getElem_not]
  cases (255#64)[i] <;> simp

def evaluate (a b : W) (s : State) : Option W :=
  (run a b 19 code s).map State.x0

set_option maxRecDepth 4096 in
set_option maxHeartbeats 800000 in
theorem larger (a b : W) (s : State) :
    evaluate a b s = some (if a.toNat < b.toNat then b else a) := by
  by_cases lt : a.toNat < b.toNat
  · have h : a.ult b = true := BitVec.ult_iff_toNat_lt.mpr lt
    have low := masked a 1
    simp at low
    simp [evaluate, code, run, put, cmp, low, h, lt]
  · have h : a.ult b = false := by simp [BitVec.ult, lt]
    have low := masked a 0
    simp at low
    simp [evaluate, code, run, put, cmp, low, h, lt]

#print axioms larger
end Selection

namespace Selection
open Flags

theorem projection (s : State) :
    (interp true s.x0 s.x17).2[1] = (cmp s).carry ∧
    (interp true s.x0 s.x17).2[2] = (cmp s).zero := by
  rw [(refinement true s.x0 s.x17).1, exact_flags]
  simp only [spec, cmp, ite_true, BitVec.getElem_or]
  split <;> split <;> split <;> split <;>
    (constructor <;> apply Bool.eq_iff_iff.mpr <;> simp_all [BitVec.ult, Nat.not_lt] <;> assumption)
#print axioms projection
end Selection

namespace Selection
open Flags Replay Boundary Package

-- The selected range is identified independently by the ELF symbol reader.
-- Do not assume the emitter produced the right bytes in Wasm.
theorem loaded {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {endOffset start : Nat}
    (cold : matchesBuild record root files bodies object link)
    (bounds : endOffset ≤ record.elf.length)
    (check : accepts runtime record.wasm (record.elf.take endOffset))
    (inside : start + 4*30 ≤ endOffset)
    (words : List.ofFn (fun i : Fin 30 => fileWord record.elf (start+4*i.val)) = code) :
    ∃ mem, init runtime record.wasm (fun _ => 0) = some mem ∧
      ∀ (a b : W) s,
        (run a b 19 (List.ofFn (fun i : Fin 30 => fetch mem (base+start+4*i.val))) s).map
          State.x0 = some (if a.toNat < b.toNat then b else a) := by
  obtain ⟨mem, initial, read⟩ := instructions cold bounds check
  refine ⟨mem, initial, ?_⟩
  intro a b s
  have same : (fun i : Fin 30 => fetch mem (base+start+4*i.val)) =
      (fun i : Fin 30 => fileWord record.elf (start+4*i.val)) := by
    funext i
    rw [read start 30 i.val inside i.isLt, cold.2.2.2.2]
  rw [same, words]
  exact larger a b s

#print axioms loaded
end Selection
