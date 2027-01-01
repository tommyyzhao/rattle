-- SPDX-License-Identifier: Apache-2.0
namespace LinkedTrace
open Package Replay Boundary MixedTrace

-- Each word must be entirely inside a single executable file range.
def permitted (loads : List Segments.Load) (offsets : Bytes) : Bool :=
  offsets.all fun p => loads.any fun s =>
    s.executable && decide (s.off ≤ p ∧ p+4 ≤ s.off+s.filesz)

theorem permitted_iff {loads : List Segments.Load} {offsets : Bytes} :
    permitted loads offsets ↔ ∀ p ∈ offsets, Elf.backed loads p 4 := by
  simp [permitted,Elf.backed,List.all_eq_true,List.any_eq_true]

-- No default value is used for any of the four bytes of a checked fetch.
theorem bytes {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {start limit : Nat} {loads : List Segments.Load}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit)) :
    ∃ ram, init runtime record.wasm (fun _ => 0) = some ram ∧
      ∀ p, Elf.backed loads p 4 → ∀ i, i < 4 →
        Elf.grown ram loads (base+p+i) = some (record.elf[p+i]?.getD 0) := by
  obtain ⟨ram,h,read⟩ := Elf.growth cold elf pack
  refine ⟨ram,h,?_⟩
  intro p backed i hi
  obtain ⟨s,hs,_,lo,fit⟩ := backed
  have all := (Segments.extent (by decide) (Nat.zero_le _) (Elf.parts.mp elf).2.1).2.2.2
  obtain ⟨eq,_,size,_⟩ := all s hs
  have byte := read s hs (p+i-s.off) (by omega)
  rw [ite_eq_left (by omega),← cold.2.2.2.2,
      show s.off+(p+i-s.off) = p+i by omega,
      show base+s.addr+(p+i-s.off) = base+p+i by omega] at byte
  exact byte

theorem installed {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {start limit target : Nat} {loads : List Segments.Load} {offsets image : Bytes}
    (cold : matchesBuild record root files bodies object link)
    (ready : Elf.Ready record.elf start limit target loads)
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (exec : permitted loads offsets)
    (ok : MixedTrace.check record.elf offsets image)
    (stack : RegisterStack.Stack) (state : FlagWrite.State) (fuel : Frame.Word) :
    ∃ ram, init runtime record.wasm (fun _ => 0) = some ram ∧
      Branches.address (base+(start+76) : Nat)
        (Branches.displacement (fetch ram (base+(start+76))) 26) = (base+target : Nat) ∧
      ∀ fallback : Nat → Nat,
        Agreement (sites (fun off => fetch
          (fun a => (Elf.grown ram loads a).getD (fallback a)) (base+off)) offsets)
          (base + offsets.headD 0) image stack state fuel := by
  obtain ⟨ram,h,read⟩ := bytes cold ready.inspected pack
  obtain ⟨other,h',_,branch⟩ := Elf.startup ready pack
  have same := Option.some.inj (h.symm.trans h')
  subst other
  refine ⟨ram,h,branch,?_⟩
  intro fallback
  have equal : sites (fun off => fetch
      (fun a => (Elf.grown ram loads a).getD (fallback a)) (base+off)) offsets =
      sites (fileWord record.elf) offsets := by
    apply List.map_congr_left
    intro p hp
    have r := read p.1 (permitted_iff.mp exec p.1 (List.of_mem_zip hp).1)
    have first := r 0 (by decide)
    simp only [Nat.add_zero] at first
    simp only [fileWord,fetch,first,r 1 (by decide),r 2 (by decide),r 3 (by decide),
      Option.getD_some]
  rw [equal]
  exact accepted (Bool.and_eq_true_iff.mp ok).2 stack state fuel

#print axioms permitted_iff
#print axioms bytes
#print axioms installed
end LinkedTrace
