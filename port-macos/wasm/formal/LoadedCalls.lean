-- SPDX-License-Identifier: Apache-2.0
namespace LoadedCalls
open Package Replay Boundary Flags Calls

-- Take exactly the four bytes of each instruction, including callees.
def snapshot (file : Bytes) (p : Path) : List (Nat × Bytes) :=
  p.map fun r => (r.1, [file[r.1]?.getD 0,file[r.1+1]?.getD 0,
    file[r.1+2]?.getD 0,file[r.1+3]?.getD 0])

def check (loads : List Segments.Load) (p : Path) (rows : List (Nat × Bytes)) : Bool :=
  LinkedTrace.permitted loads (p.map Prod.fst) &&
  rows.all (fun r => r.2.length == 4) &&
  (rows.map fun r => (r.1,fileWord r.2 0)) == p

theorem checked {loads : List Segments.Load} {file : Bytes} {p : Path}
    (h : check loads p (snapshot file p)) :
    ∀ r ∈ p, Elf.backed loads r.1 4 ∧ fileWord file r.1 = r.2 := by
  simp only [check,Bool.and_eq_true,beq_iff_eq] at h
  obtain ⟨⟨exec,_⟩,eq⟩ := h
  intro r hr
  refine ⟨LinkedTrace.permitted_iff.mp exec _ (List.mem_map_of_mem hr),?_⟩
  rw [snapshot,List.map_map] at eq
  conv at eq => rhs; rw [← List.map_id p]
  have row := List.map_eq_map_iff.mp eq r hr
  simpa [fileWord,fetch] using congrArg Prod.snd row

theorem calls {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {start limit : Nat} {loads : List Segments.Load}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (ok : ∀ p ∈ [difference,product,left,right], check loads p (snapshot record.elf p)) :
    ∃ ram, init runtime record.wasm (fun _ => 0) = some ram ∧
      ∀ (fallback : Nat → Nat) (f : Calls.Function) (a b fp ret : W) (cells : Cells) (q : W),
        executable ret → outside q →
        call (readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) (path a b f))
          (entry f) a b fp ret cells q =
          some (specification a b f,ret,stack+8,fp,ret,cells q) := by
  obtain ⟨ram,h,read⟩ := LinkedTrace.bytes cold elf pack
  refine ⟨ram,h,?_⟩
  intro fallback f a b fp ret cells q safe out
  have member : path a b f ∈ [difference,product,left,right] := by
    cases f <;> by_cases h : a.ult b <;> simp [path,h]
  have eq : readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) (path a b f) =
      path a b f := by
    unfold readPath
    conv => rhs; rw [← List.map_id (path a b f)]
    apply List.map_congr_left
    intro row hr
    obtain ⟨backed,word⟩ := checked (ok _ member) row hr
    have r := read row.1 backed
    have first := r 0 (by decide)
    simp only [Nat.add_zero] at first
    refine Prod.ext rfl ?_
    change Boundary.fetch (fun i => (Elf.grown ram loads i).getD (fallback i)) (Package.base+row.1) = row.2
    rw [← word]
    simp only [fileWord,fetch,first,r 1 (by decide),r 2 (by decide),r 3 (by decide),
      Option.getD_some]
  rw [eq]
  cases f
  · exact subtract a b fp ret cells q safe out
  · exact multiply a b fp ret cells q safe out
  · exact select a b fp ret cells q safe out

#print axioms checked
#print axioms calls
end LoadedCalls
