-- SPDX-License-Identifier: Apache-2.0
-- Re-read the same ELF64 program headers after stripping symbol tables.
namespace Elf
open Package Segments

def little (image : Bytes) (p : Nat) : Nat → Nat
  | 0 => 0
  | n+1 => image[p]?.getD 0 + 256 * little image (p+1) n

def row (file : Bytes) (p : Nat) : Option Load :=
  if little file p 4 = 1 then
    some ⟨little file (p+8) 8,little file (p+16) 8,little file (p+32) 8,
      little file (p+40) 8,little file (p+4) 4 % 2 == 1⟩
  else none

def rows (file : Bytes) (table count : Nat) : List Load :=
  ((List.range count).map (fun i => row file (table+56*i))).filterMap id

def header (file : Bytes) : Bool :=
  little file 0 4 == 0x464c457f && little file 4 3 == 0x010102 &&
  little file 16 4 == 0xb70003 && little file 20 4 == 1 &&
  little file 52 2 == 64 && little file 54 2 == 56

def directory (file : Bytes) : Option (Nat × List Load) :=
  let table := little file 32 8
  let count := little file 56 2
  if header file ∧ 64 ≤ table ∧ table+56*count ≤ file.length then
    some (little file 24 8,rows file table count)
  else none

theorem field (image : Bytes) (p n limit : Nat) (bound : p+n ≤ limit) :
    little (image.take limit) p n = little image p n := by
  induction n generalizing p with
  | zero => rfl
  | succ n ih =>
    rw [little,little,ih (p+1) (by omega)]
    simp [show p < limit by omega]

theorem entry (image : Bytes) (p limit : Nat) (fit : p+56 ≤ limit) :
    row (image.take limit) p = row image p := by
  unfold row
  rw [field image p 4 limit (by omega),field image (p+8) 8 limit (by omega),
    field image (p+16) 8 limit (by omega),field image (p+32) 8 limit (by omega),
    field image (p+40) 8 limit (by omega),field image (p+4) 4 limit (by omega)]

theorem prefixRows (image : Bytes) (table count limit : Nat)
    (fit : table+56*count ≤ limit) :
    rows (image.take limit) table count = rows image table count := by
  unfold rows
  congr 1
  apply List.map_congr_left
  intro i hi
  have h := List.mem_range.mp hi
  exact entry image _ _ (by omega)

theorem directoryRead {image : Bytes} {limit start : Nat} {loads : List Load}
    (ok : directory image = some (start,loads))
    (fit : little image 32 8 + 56*little image 56 2 ≤ limit) :
    directory (image.take limit) = some (start,loads) := by
  have good : header image ∧ 64 ≤ little image 32 8 ∧
      little image 32 8 + 56*little image 56 2 ≤ image.length := by
    simp only [directory] at ok
    split at ok
    · assumption
    · contradiction
  have sz := good.2.1
  have h : header (image.take limit) = header image := by
    unfold header
    rw [field image 0 4 limit (by omega),field image 4 3 limit (by omega),
      field image 16 4 limit (by omega),field image 20 4 limit (by omega),
      field image 52 2 limit (by omega),field image 54 2 limit (by omega)]
  unfold directory
  simp only [field image 32 8 limit (by omega),field image 56 2 limit (by omega),
    field image 24 8 limit (by omega),h,prefixRows image _ _ limit fit]
  simpa [directory,good.1,sz,good.2.2,Nat.le_min,fit] using ok

theorem rescan {file : Bytes} {prev top limit : Nat} {loads : List Load}
    (ordered : prev ≤ top) (start : prev ≤ file.length)
    (ok : scan file prev top loads = some limit) :
    scan (file.take limit) prev top loads = some limit := by
  induction loads generalizing prev top with
  | nil => exact ok
  | cons s rest ih =>
    rw [scan] at ok ⊢
    split at ok
    · rename_i checks
      obtain ⟨order,addr,sz,fit,maxAddr,clear⟩ := checks
      have bound := (extent (by omega) fit ok).1
      have same : zeros (file.take limit) prev s.off = zeros file prev s.off := by
        unfold zeros
        rw [List.drop_take,List.take_take,Nat.min_eq_left (by omega)]
      rw [ite_eq_left ⟨order,addr,sz,by simp; omega,maxAddr,same.trans clear⟩]
      exact ih (by omega) fit ok
    · contradiction

def inspect (file : Bytes) : Option (Nat × List Load × Nat) := do
  let (start,loads) ← directory file
  let limit ← scan file 0 0 loads
  if little file 32 8 + 56*little file 56 2 ≤ limit then
    some (start,loads,limit)
  else none

theorem parts {file : Bytes} {start limit : Nat} {loads : List Load} :
    inspect file = some (start,loads,limit) ↔
      directory file = some (start,loads) ∧ scan file 0 0 loads = some limit ∧
      little file 32 8 + 56*little file 56 2 ≤ limit := by
  cases hd : directory file with
  | none => simp [inspect,hd]
  | some pair =>
    obtain ⟨p,ls⟩ := pair
    cases hs : scan file 0 0 ls with
    | none => simp [inspect,hd]; grind
    | some n =>
      by_cases ok : little file 32 8 + 56*little file 56 2 ≤ n <;>
        simp [inspect,hd,hs,ok] <;> grind

theorem readback {file : Bytes} {start limit : Nat} {loads : List Load}
    (ok : inspect file = some (start,loads,limit)) :
    inspect (file.take limit) = some (start,loads,limit) ∧
    (file.take limit).length = limit := by
  obtain ⟨hd,hs,fit⟩ := parts.mp ok
  have bound := (extent (by decide) (Nat.zero_le _) hs).2.1
  have off : 64 ≤ little file 32 8 := by
    simp only [directory] at hd
    split at hd
    · simp_all
    · contradiction
  refine ⟨parts.mpr ⟨directoryRead hd fit,rescan (by decide) (Nat.zero_le _) hs,?_⟩,
    by simp [bound]⟩
  rw [field file 32 8 limit (by omega),field file 56 2 limit (by omega)]
  exact fit

def backed (loads : List Load) (atByte len : Nat) : Prop :=
  ∃ s ∈ loads, s.executable = true ∧ s.off ≤ atByte ∧ atByte+len ≤ s.off+s.filesz

-- The host skips the native startup and jumps through its signed B.
structure Ready (file : Bytes) (start limit target : Nat) (loads : List Load) : Prop where
  inspected : inspect file = some (start,loads,limit)
  aligned : (start+76)%4 = 0
  stub : backed loads (start+72) 8
  setup : little file (start+72) 4 = 0x1000005c
  branch : little file (start+76) 4 / 2^26 = 5
  destination : (target : Int) = ((start+76 : Nat) : Int) +
    Branches.sx (little file (start+76) 4) 26 * 4
  code : backed loads target 4

theorem range {file : Bytes} {start limit p size : Nat} {loads : List Load}
    (h : inspect file = some (start,loads,limit)) (good : backed loads p size) :
    p+size ≤ limit := by
  obtain ⟨s,mem,_,_,fit⟩ := good
  have all := (extent (by decide) (Nat.zero_le _) (parts.mp h).2.1).2.2.2
  exact Nat.le_trans fit (all s mem).2.1

theorem readyPrefix {file : Bytes} {start limit target : Nat} {loads : List Load}
    (h : Ready file start limit target loads) :
    Ready (file.take limit) start limit target loads := by
  have bound := range h.inspected h.stub
  have setup := field file (start+72) 4 limit (by omega)
  have jump := field file (start+76) 4 limit (by omega)
  exact ⟨(readback h.inspected).1,h.aligned,h.stub,setup.trans h.setup,
    by rw [jump]; exact h.branch,by rw [jump]; exact h.destination,h.code⟩

theorem word (file : Bytes) (p : Nat) : little file p 4 = Boundary.fileWord file p := by
  simp [little,Boundary.fileWord,Boundary.fetch,Nat.add_assoc]
  omega

theorem startup {runtime wasm file : Bytes} {start limit target : Nat} {loads : List Load}
    (h : Ready file start limit target loads)
    (pack : Replay.accepts runtime wasm (file.take limit)) :
    ∃ mem, init runtime wasm (fun _ => 0) = some mem ∧
      Boundary.fetch mem (base+target) = Boundary.fileWord file target ∧
      Branches.address (base+(start+76) : Nat)
        (Branches.displacement (Boundary.fetch mem (base+(start+76))) 26) = (base+target : Nat) := by
  have canonical := Replay.canonical pack
  have len := (readback h.inspected).2
  have stub := range h.inspected h.stub
  have body := range h.inspected h.code
  have dest := (readyPrefix h).destination
  rw [word] at dest
  obtain ⟨_,_,_,_,_,_,_,_,fit⟩ := pack
  rw [canonical]
  rw [← word file target,← field file target 4 limit body,word]
  exact Boundary.entry runtime _ _ fit _ (by omega) _ (by omega) dest

#print axioms field
#print axioms entry
#print axioms prefixRows
#print axioms directoryRead
#print axioms rescan
#print axioms parts
#print axioms readback
#print axioms range
#print axioms readyPrefix
#print axioms word
#print axioms startup
end Elf

namespace Elf
open Package Segments Replay

-- Cold starts allocate a page-aligned stack and argv area beyond all loads.
def high : List Load → Nat
  | [] => 0
  | s::ss => max (s.addr+s.memsz) (high ss)

def stack (loads : List Load) := ((base+high loads+65535)/65536)*65536 + 64*1024*1024
def request (loads : List Load) := stack loads + 1024*1024

-- Successful growth preserves the old prefix, zeroes new pages and
-- leaves addresses beyond the new memory unavailable.
def grown (old : Nat → Nat) (loads : List Load) (p : Nat) : Option Nat :=
  if p < capacity then some (old p)
  else if p < request loads then some 0 else none

theorem above (loads : List Load) (s : Load) (hs : s ∈ loads) :
    s.addr+s.memsz ≤ high loads := by
  induction loads with
  | nil => contradiction
  | cons a rest ih =>
    rw [high]
    rcases List.mem_cons.mp hs with rfl | h
    · exact Nat.le_max_left _ _
    exact Nat.le_trans (ih h) (Nat.le_max_right _ _)

theorem room (loads : List Load) (s : Load) (hs : s ∈ loads) :
    base+s.addr+s.memsz+64*1024*1024 ≤ stack loads ∧ request loads % 65536 = 0 := by
  have top := above loads s hs
  unfold request stack
  omega

theorem growth {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {start limit : Nat} {loads : List Load}
    (cold : matchesBuild record root files bodies object link)
    (elf : inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit)) :
    ∃ mem, init runtime record.wasm (fun _ => 0) = some mem ∧
      ∀ s ∈ loads, ∀ k, k < s.memsz →
        grown mem loads (base+s.addr+k) =
          some (if k < s.filesz then (link (object root files))[s.off+k]?.getD 0 else 0) := by
  have layout := (parts.mp elf).2.1
  obtain ⟨mem,loaded,bytes⟩ := mapped cold layout pack
  refine ⟨mem,loaded,?_⟩
  intro s hs k hk
  have space := (room loads s hs).1
  unfold grown request
  split
  · rw [bytes s hs k hk]
  · obtain ⟨addr,fit,_,_⟩ := (extent (by decide) (Nat.zero_le _) layout).2.2.2 s hs
    have len := (readback elf).2
    obtain ⟨_,_,_,_,_,_,_,_,cap⟩ := pack
    rw [ite_eq_left (by omega),ite_eq_right (by omega)]

#print axioms above
#print axioms room
#print axioms growth
end Elf
