-- SPDX-License-Identifier: Apache-2.0
-- After decoding PT_LOAD records. Offsets are relative to the load bias.
namespace Segments
open Package Replay Boundary

structure Load where
  off : Nat
  addr : Nat
  filesz : Nat
  memsz : Nat
  executable : Bool

def zeros (file : Bytes) (lo hi : Nat) : Bool :=
  ((file.drop lo).take (hi-lo)).all (· == 0)

def scan (file : Bytes) : Nat → Nat → List Load → Option Nat
  | prev, _, [] => some prev
  | prev, top, s::rest =>
    if top ≤ s.off ∧ s.off = s.addr ∧ s.filesz ≤ s.memsz ∧
      s.off+s.filesz ≤ file.length ∧ base+s.off+s.memsz ≤ 2^32 ∧ zeros file prev s.off then
      scan file (s.off+s.filesz) (s.off+s.memsz) rest
    else none

theorem gap {file : Bytes} {lo hi i : Nat} (ok : zeros file lo hi = true)
    (fit : hi ≤ file.length) (fromLo : lo ≤ i) (toHi : i < hi) :
    file[i]?.getD 0 = 0 := by
  simp only [zeros,List.all_eq_true,beq_iff_eq] at ok
  have pos : i-lo < ((file.drop lo).take (hi-lo)).length := by simp; omega
  have h := ok _ (List.getElem_mem pos)
  simp only [List.getElem_take,List.getElem_drop, Nat.add_sub_of_le fromLo] at h
  simpa [show i < file.length by omega] using h

def covered (file : Bytes) (limit : Nat) (s : Load) : Prop :=
  s.off = s.addr ∧ s.off+s.filesz ≤ limit ∧ s.filesz ≤ s.memsz ∧
  ∀ i, s.off+s.filesz ≤ i → i < s.off+s.memsz → i < limit → file[i]?.getD 0 = 0

-- The preceding segment's BSS can extend into the copied prefix, or
-- beyond the final byte if there are no following loads.
theorem extent {file : Bytes} {prev top limit : Nat} {loads : List Load}
    (ordered : prev ≤ top) (start : prev ≤ file.length) (ok : scan file prev top loads = some limit) :
    prev ≤ limit ∧ limit ≤ file.length ∧
    (∀ i, prev ≤ i → i < top → i < limit → file[i]?.getD 0 = 0) ∧
    (∀ s ∈ loads, covered file limit s) := by
  induction loads generalizing prev top with
  | nil =>
    simp only [scan,Option.some.injEq] at ok
    subst limit
    exact ⟨Nat.le_refl _,start,fun _ h _ k => False.elim (by omega),by simp⟩
  | cons s rest ih =>
    rw [scan] at ok
    split at ok
    · rename_i checks
      obtain ⟨order,addr,sz,fit,_,clear⟩ := checks
      obtain ⟨bound,len,tail,others⟩ := ih (by omega) fit ok
      refine ⟨?_,len,fun i lo hi _ => gap clear (by omega) lo (by omega),?_⟩
      · omega
      · intro seg h
        rcases List.mem_cons.mp h with rfl | mem
        · exact ⟨addr,bound,sz,tail⟩
        exact others seg mem
    · contradiction

theorem mapped {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {limit : Nat} {loads : List Load}
    (cold : matchesBuild record root files bodies object link)
    (layout : scan record.elf 0 0 loads = some limit)
    (pack : accepts runtime record.wasm (record.elf.take limit)) :
    ∃ mem, init runtime record.wasm (fun _ => 0) = some mem ∧
      ∀ s ∈ loads, ∀ k, k < s.memsz →
        mem (base+s.addr+k) =
          if k < s.filesz then (link (object root files))[s.off+k]?.getD 0 else 0 := by
  obtain ⟨_,bound,_,all⟩ := extent (by decide) (Nat.zero_le _) layout
  obtain ⟨mem,initEq,inside,outside⟩ := loadedImage cold bound pack
  refine ⟨mem,initEq,?_⟩
  intro s hs k hk
  obtain ⟨addr,fit,_,tail⟩ := all s hs
  rw [← addr,Nat.add_assoc]
  split
  · exact inside _ (by omega)
  by_cases h : s.off+k < limit
  · rw [inside _ h,← cold.2.2.2.2]
    exact tail _ (by omega) (by omega) h
  exact outside _ (by omega)

-- Check the word sequence from an executable file range, then transfer
-- the register checker result to the instructions fetched after loading.
theorem translated {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {limit start count : Nat} {loads : List Load} {s : Load} {code : Bytes}
    (cold : matchesBuild record root files bodies object link)
    (layout : scan record.elf 0 0 loads = some limit)
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (region : s ∈ loads) (exec : s.executable = true)
    (lo : s.off ≤ start) (hi : start+4*count ≤ s.off+s.filesz)
    (ok : RegisterStack.check (Linked.slice (fileWord record.elf) start count) code = true)
    (bank : Frame.Bank) (fuel : Frame.Word) (stack : RegisterStack.Stack) :
    ∃ mem xs final, init runtime record.wasm (fun _ => 0) = some mem ∧
      (Linked.slice (fetch mem) (base+start) count).mapM Registers.decode = some xs ∧
      RegisterStack.Runs code (Frame.enter bank fuel) stack final stack ∧
      final 0 = fuel ∧ Frame.commit bank final = xs.foldl Registers.step bank ∧
      (∀ k, k < count → ∃ t ∈ loads, t.executable = true ∧ t.addr ≤ start+4*k ∧
        start+4*k+4 ≤ t.addr+t.filesz) := by
  obtain ⟨_,bound,_,all⟩ := extent (by decide) (Nat.zero_le _) layout
  obtain ⟨addr,fit,_,_⟩ := all s region
  obtain ⟨mem,initEq,read⟩ := instructions cold bound pack
  have eq : Linked.slice (fetch mem) (base+start) count =
      Linked.slice (fileWord record.elf) start count := by
    apply List.map_congr_left
    intro i idx
    rw [read start count i (by omega) (List.mem_range.mp idx),← cold.2.2.2.2]
  obtain ⟨xs,final,dec,run,gas,bankEq⟩ := RegisterStack.sound _ _ bank fuel stack ok
  exact ⟨mem,xs,final,initEq,eq.symm ▸ dec,run,gas,bankEq,
    fun k hk => ⟨s,region,exec,by omega,by omega⟩⟩

def productBytes : Bytes := [66,0,32,1,32,18,126,124,33,1]
theorem productStep (state : Calls.State) (bank : Frame.Bank) (fuel : Frame.Word)
    (stack : RegisterStack.Stack) (agree : ∀ r, r < 31 → bank (8*r) = state.regs r) :
    ∃ next final, Calls.step 0x9b117c00 state = some next ∧
      RegisterStack.Runs productBytes (Frame.enter bank fuel) stack final stack ∧
      final 0 = fuel ∧ next.pc = state.pc+4 ∧ next.mem = state.mem ∧
      next.lhs = state.lhs ∧ next.rhs = state.rhs ∧
      (∀ r, r < 31 → Frame.commit bank final (8*r) = next.regs r) := by
  have ok : RegisterStack.check [0x9b117c00] productBytes = true := by decide +kernel
  obtain ⟨xs,final,decode,run,gas,commit⟩ := RegisterStack.sound _ _ bank fuel stack ok
  change some [Registers.Inst.mk .madd 0 0 17 31] = some xs at decode
  cases Option.some.inj decode
  refine ⟨Calls.put {state with pc := state.pc+4} 0 (state.regs 0 * state.regs 17),
    final,rfl,run,gas,rfl,rfl,rfl,rfl,?_⟩
  intro r hr
  rw [commit]
  have zero : bank 0 = state.regs 0 := agree 0 (by decide)
  have rhs : bank 136 = state.regs 17 := agree 17 (by decide)
  by_cases h : r = 0
  · subst r
    simp [Registers.step,Registers.arm,Frame.operand,Calls.put,zero,rhs]
  · simp [Registers.step,Calls.put,h,agree r hr,show 8*r ≠ 0 by omega]

#print axioms gap
#print axioms extent
#print axioms mapped
#print axioms translated
#print axioms productStep
end Segments
