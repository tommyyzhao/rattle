-- SPDX-License-Identifier: Apache-2.0
-- Concatenated after Package.lean and Boundary.lean. Prove the converse of packaging:
-- a successful read at a consumer determines the whole byte string.
namespace Replay
open Package

-- Once a continuation group was read, the final group must be nonzero.
def size : Nat → Bytes → Option (Nat × Bytes)
  | 0, _ | _, [] => none
  | k+1, x::xs =>
    if x < 128 then some (x,xs)
    else if x < 256 then
      match size k xs with
      | some (hi,rest) => if hi = 0 then none else some (x-128 + 128*hi,rest)
      | none => none
    else none

theorem minimal {k n : Nat} {xs rest : Bytes} (ok : size k xs = some (n,rest)) :
    xs = emit k n ++ rest := by
  induction k generalizing n xs with
  | zero => simp [size] at ok
  | succ k ih =>
    cases xs with
    | nil => simp [size] at ok
    | cons x xs =>
      simp only [size] at ok
      split at ok
      · obtain ⟨rfl,rfl⟩ := Option.some.inj ok
        simp [emit, *]
      split at ok
      · cases h : size k xs with
        | none => simp [h] at ok
        | some pair =>
          obtain ⟨hi,tail⟩ := pair
          simp only [h] at ok
          split at ok
          · contradiction
          · obtain ⟨rfl,rfl⟩ := Option.some.inj ok
            rw [ih h,emit,ite_eq_right (by omega)]
            simp only [List.cons_append,List.cons.injEq]
            constructor
            · omega
            · rw [show (x - 128 + 128 * hi) / 128 = hi by omega]
      · contradiction

-- Match both exact lengths, the fixed tag and the complete suffix.
def accepts (runtime wasm file : Bytes) : Prop :=
  wasm.take runtime.length = runtime ∧
  ∃ sectionBytes data encoded : Bytes,
    wasm.drop runtime.length = 11::sectionBytes ∧
    size 4 sectionBytes = some (data.length,data) ∧
    data = tag ++ encoded ∧
    size 4 encoded = some (file.length,file) ∧
    base + file.length ≤ capacity

theorem canonical {runtime wasm file : Bytes} (ok : accepts runtime wasm file) :
    wasm = runtime ++ segment file := by
  obtain ⟨head, sectionBytes, data, encoded, tail, outer, tagEq, inner, _⟩ := ok
  have eq := List.take_append_drop runtime.length wasm
  rw [head,tail,minimal outer,tagEq,minimal inner] at eq
  simpa [segment,List.append_assoc] using eq.symm

theorem encoded (k n : Nat) (rest : Bytes) (fit : n < 128^k) (pos : 0 < k) :
    size k (emit k n ++ rest) = some (n,rest) := by
  induction k generalizing n with
  | zero => omega
  | succ k ih =>
    rw [Nat.pow_succ] at fit
    by_cases small : n < 128
    · simp [size, emit, small]
    · have byte : n % 128 + 128 < 256 := by omega
      have high : ¬n % 128 + 128 < 128 := by omega
      have kp : 0 < k := by
        apply Nat.pos_of_ne_zero
        intro h
        clear pos
        subst k
        simp at fit
        omega
      have nz : n/128 ≠ 0 := by omega
      simp [emit, small, size, byte, high, ih (n/128) (by omega) kp, nz, Nat.mod_add_div]

theorem complete (runtime file : Bytes) (fit : base + file.length ≤ capacity) :
    accepts runtime (runtime ++ segment file) file := by
  have bound : file.length < 128^4 := by unfold base capacity at fit; omega
  let data := tag ++ emit 4 file.length ++ file
  have full : data.length < 128^4 := by
    have len := length_bound 4 file.length
    simp only [data, List.length_append, show tag.length = 8 from rfl]
    unfold base capacity at fit
    omega
  refine ⟨by simp, emit 4 data.length ++ data, data, emit 4 file.length ++ file,
    by simp [segment,data], encoded 4 _ _ full (by decide), ?_, encoded 4 _ _ bound (by decide), fit⟩
  simp [data]

#print axioms complete
#print axioms minimal
#print axioms canonical
end Replay

namespace Replay
open Package

-- Version identifiers are opaque, including the crate name bytes.
abbrev Version := Bytes × Nat
structure Header where
  compiler : Bytes
  own : List Version
  used : List Version

def linked (b o : Header) (libs : List Header) : Prop :=
  b.compiler = o.compiler ∧ b.own.length = 4 ∧ o.own.length = 2 ∧
  b.own.take 2 = o.own ∧ b.used = o.used ∧
  (∀ l ∈ libs, l.compiler = b.compiler) ∧
  (∀ v ∈ o.used, v ∈ libs.flatMap Header.own)

theorem interfaces {b o : Header} {libs : List Header} (ok : linked b o libs) :
    (∃ all exported, b.own = o.own ++ [all,exported]) ∧
    ∀ v ∈ b.used, ∃ l ∈ libs, l.compiler = o.compiler ∧ v ∈ l.own := by
  obtain ⟨source, four, _, same, used, compilers, provided⟩ := ok
  constructor
  · have tail : (b.own.drop 2).length = 2 := by simp [four]
    have pair : ∃ a c, b.own.drop 2 = [a,c] := by
      generalize b.own.drop 2 = xs at *
      match xs with
      | [a,c] => exact ⟨a,c,rfl⟩
      | [] | [_] | _::_::_::_ => simp at tail
    obtain ⟨a,c,h⟩ := pair
    exact ⟨a,c,by rw [← h, ← same,List.take_append_drop]⟩
  · rw [used]
    intro v hv
    obtain ⟨l,member,own⟩ := List.mem_flatMap.mp (provided v hv)
    exact ⟨l,member,(compilers l member).trans source,own⟩

-- Antecedents are the cold stage observations and the consumer readback.
-- Object generation is a separate source pass, not a function of the dump.
structure Record where
  root : Bytes
  files : List (Bytes × Bytes)
  bodies : Bytes
  object : Bytes
  elf : Bytes
  wasm : Bytes

abbrev Pass := Bytes → List (Bytes × Bytes) → Bytes

def matchesBuild (record : Record) (root : Bytes) (files : List (Bytes × Bytes))
    (bodies object : Pass) (link : Bytes → Bytes) : Prop :=
  record.root = root ∧ record.files = files ∧
  record.bodies = bodies root files ∧ record.object = object root files ∧
  record.elf = link (object root files)

-- endOffset is the greatest file-backed PT_LOAD end. Every mapped byte
-- in that prefix is observed unchanged and the final BSS starts at zero.
theorem loadedImage {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {endOffset : Nat}
    (cold : matchesBuild record root files bodies object link)
    (bounds : endOffset ≤ record.elf.length)
    (check : accepts runtime record.wasm (record.elf.take endOffset)) :
    ∃ mem, init runtime record.wasm (fun _ => 0) = some mem ∧
      (∀ i, i < endOffset → mem (base+i) = (link (object root files))[i]?.getD 0) ∧
      (∀ i, endOffset ≤ i → mem (base+i) = 0) := by
  have eq := canonical check
  obtain ⟨_,_,_,_,_,_,_,_,fit⟩ := check
  obtain ⟨mem, load, inside, outside⟩ := loaded runtime _ (fun _ => 0) fit
  refine ⟨mem, eq.symm ▸ load, ?_, ?_⟩
  · intro i hi
    have h : i < (record.elf.take endOffset).length := by simp; omega
    rw [inside i h, List.getElem_take, ← cold.2.2.2.2]
    simp [show i < record.elf.length by omega]
  · intro i hi
    apply outside
    right
    simp
    omega

#print axioms interfaces
#print axioms loadedImage
end Replay

namespace Replay
open Package

-- Eliminating the runtime prefix and decoding the suffix recovers only
-- one file. Therefore distinct mapped images cannot share a package.
theorem unique {r w a b : Bytes} (first : accepts r w a)
    (second : accepts r w b) : a = b := by
  have left := canonical first
  have right := canonical second
  obtain ⟨_,_,_,_,_,_,_,_,fitA⟩ := first
  obtain ⟨_,_,_,_,_,_,_,_,fitB⟩ := second
  have same := List.append_cancel_left (left.symm.trans right)
  have result := payload a fitA
  rw [same, payload b fitB] at result
  exact (Option.some.inj result).symm

-- A replay pins all four stages, including nonloaded ELF metadata.
theorem deterministic {a b : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    (endOffset : Bytes → Nat)
    (left : matchesBuild a root files bodies object link)
    (right : matchesBuild b root files bodies object link)
    (wa : accepts runtime a.wasm (a.elf.take (endOffset a.elf)))
    (wb : accepts runtime b.wasm (b.elf.take (endOffset b.elf))) :
    a = b := by
  have x := canonical wa
  have y := canonical wb
  cases a
  cases b
  simp only [matchesBuild] at left right
  obtain ⟨rfl,rfl,lm,lo,le⟩ := left
  obtain ⟨rr,rf,rm,ro,re⟩ := right
  simp_all
#print axioms unique
#print axioms deterministic
end Replay

namespace Replay
open Package Boundary

-- Linker symbol offsets are relative to the ELF load bias. A symbol may
-- end exactly at the last mapped byte. The property is simultaneous over
-- every instruction of every chosen range, before the startup guest runs.
theorem instructions {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {endOffset : Nat}
    (cold : matchesBuild record root files bodies object link)
    (bounds : endOffset ≤ record.elf.length)
    (check : accepts runtime record.wasm (record.elf.take endOffset)) :
    ∃ mem, init runtime record.wasm (fun _ => 0) = some mem ∧
      ∀ start count index, start+4*count ≤ endOffset → index < count →
      fetch mem (base+start+4*index) =
        fileWord (link (object root files)) (start+4*index) := by
  obtain ⟨mem, load, read, _⟩ := loadedImage cold bounds check
  refine ⟨mem, load, ?_⟩
  intro start count index fit inside
  unfold fileWord fetch
  simp only [Nat.add_assoc]
  rw [read _ (by omega),read _ (by omega),read _ (by omega),read _ (by omega)]
#print axioms instructions
end Replay
