-- SPDX-License-Identifier: Apache-2.0
-- Sequential object area after the version and depth headers and before
-- the index. The inputs are the paired length and checksum columns.
namespace ObjectFile
open Package VersionBlock

abbrev Index := List (Nat × Nat)

def blocks (hash : Bytes → Nat) : Index → Bytes → Option (List Bytes)
  | [], xs => if xs.isEmpty then some [] else none
  | (n,sum)::idx, xs =>
    if 9 ≤ n ∧ n ≤ xs.length ∧ hash (xs.take (n-8)) = sum ∧
        (xs.take n).drop (n-8) = little 8 sum then
      (blocks hash idx (xs.drop n)).map (xs.take n :: ·)
    else none

theorem coverage {hash : Bytes → Nat} {idx : Index} {xs : Bytes} {out : List Bytes}
    (ok : blocks hash idx xs = some out) :
    out.flatten = xs ∧ out.map List.length = idx.map Prod.fst ∧
    ∀ b ∈ out, 9 ≤ b.length ∧ b.drop (b.length-8) = little 8 (hash (b.take (b.length-8))) := by
  induction idx generalizing xs out with
  | nil =>
    cases xs <;> simp [blocks] at ok
    simp [ok]
  | cons pair idx ih =>
    obtain ⟨n,sum⟩ := pair
    rw [blocks] at ok
    split at ok
    · rename_i h
      obtain ⟨lo,hi,ck,tail⟩ := h
      obtain ⟨rest,recOk,rfl⟩ := Option.map_eq_some_iff.mp ok
      obtain ⟨flat,lens,valid⟩ := ih recOk
      have len : (xs.take n).length = n := by simp [hi]
      refine ⟨by simp [flat],by simp [lens,hi],?_⟩
      intro b mem
      rcases List.mem_cons.mp mem with rfl | later
      · rw [len,List.take_take,Nat.min_eq_left (Nat.sub_le n 8),ck]
        exact ⟨lo,tail⟩
      · exact valid b later
    · contradiction

theorem extent {hash : Bytes → Nat} {idx : Index} {xs b : Bytes} {out : List Bytes}
    (ok : blocks hash idx xs = some out) {i : Nat} (hit : out[i]? = some b) :
    (xs.drop ((idx.take i).map Prod.fst).sum).take b.length = b := by
  obtain ⟨flat,lens,_⟩ := coverage ok
  rw [← flat, List.map_take, ← lens, ← List.map_take, ← List.length_flatten]
  have decomp := List.take_append_drop i out
  have suffix := List.drop_eq_getElem_cons (List.getElem?_eq_some_iff.mp hit).choose
  rw [(List.getElem?_eq_some_iff.mp hit).choose_spec] at suffix
  rw [suffix] at decomp
  conv => lhs; arg 2; arg 2; rw [← decomp]
  simp

-- The start of a function declaration, after its enclosing group count
-- or a preceding definition. Names and interfaces can contain arbitrary bytes.
def field (size : Bytes → Option (Nat × Bytes)) (xs : Bytes) : Option (Bytes × Bytes) := do
  let (n,tail) ← size xs
  if n ≤ tail.length then return (tail.take n,tail.drop n) else none

theorem sized {size : Bytes → Option (Nat × Bytes)} {emit : Nat → Bytes}
    (canonical : ∀ {xs n rest}, size xs = some (n,rest) → xs = emit n ++ rest)
    {xs value rest : Bytes} (ok : field size xs = some (value,rest)) :
    xs = emit value.length ++ value ++ rest := by
  cases h : size xs with
  | none => simp [field,h] at ok
  | some pair =>
    obtain ⟨n,tail⟩ := pair
    by_cases bound : n ≤ tail.length
    · simp [field,h,bound] at ok
      obtain ⟨rfl,rfl⟩ := ok
      rw [canonical h,List.append_assoc,List.take_append_drop,List.length_take,Nat.min_eq_left bound]
    · simp [field,h,bound] at ok

def functionBody : Bytes → Option (Nat × Bytes × Bytes × Bytes × Bytes)
  | 0::xs => do
    let (id,a) ← word 8 xs
    let (name,b) ← field readLength a
    let (iface,c) ← field (word 4) b
    let 0::d := c | none
    let (code,rest) ← field (word 4) d
    return (id,name,iface,code,rest)
  | _ => none

theorem exactBody {xs name iface code rest : Bytes} {id : Nat}
    (ok : functionBody xs = some (id,name,iface,code,rest)) :
    xs = [0] ++ little 8 id ++ lengthBytes name.length ++ name ++
      little 4 iface.length ++ iface ++ [0] ++ little 4 code.length ++ code ++ rest := by
  match xs with
  | [] => simp [functionBody] at ok
  | tag::xs =>
    cases tag with
    | succ => simp [functionBody] at ok
    | zero =>
      simp only [functionBody,bind,Option.bind_eq_some_iff] at ok
      obtain ⟨⟨i,a⟩,hi,h⟩ := ok
      obtain ⟨⟨n,b⟩,hn,h⟩ := h
      obtain ⟨⟨f,c⟩,hf,h⟩ := h
      match c with
      | [] => contradiction
      | (t+1)::d => contradiction
      | 0::d =>
        simp only [Option.bind_eq_some_iff] at h
        obtain ⟨⟨v,r⟩,hv,he⟩ := h
        simp at he
        obtain ⟨rfl,rfl,rfl,rfl,rfl⟩ := he
        dsimp only at hn hf
        rw [(invert 8 hi).1,sized (emit:=lengthBytes) (fun h => (canonicalLength h).1) hn,
          sized (emit:=little 4) (fun h => (invert 4 h).1) hf,
          sized (emit:=little 4) (fun h => (invert 4 h).1) hv]
        simp

#print axioms coverage
#print axioms extent
#print axioms sized
#print axioms exactBody
end ObjectFile

namespace ObjectFile
open Package VersionBlock

def probe : Bytes := [48,0,0,0,0,3,1]

def near (id : Nat) : Bytes :=
  [2] ++ probe ++ [100,0,0,0,0,0] ++ little 8 id

def words (src : List Int) : Bytes := src.flatMap fun x => little 4 x.toNat

-- Parse the two records separately. The reference is supplied by the
-- observer, but it must be encoded exactly in the caller relocation.
def call (caller helper : Bytes) (pc target : Int) (reference : Nat)
    (before after : List Int) : Bool :=
  match functionBody caller, functionBody helper with
  | some (_,name,_,body,refs), some (symbol,callee,_,impl,fixups) =>
    decide (name = "wordmath::product".toUTF8.data.toList.map UInt8.toNat ∧
      callee = "core::num::unsigned::arithmetic::impl-u64::wrapping_mul".toUTF8.data.toList.map UInt8.toNat ∧
      refs = near reference ∧ fixups = 1::probe ∧
      (body.drop 80).take 24 = words before ∧ (impl.drop 80).take 4 = little 4 0x9b117c00) &&
    Relocation.accepts pc target symbol reference before after
  | _, _ => false

theorem resolved {caller helper : Bytes} {pc target : Int} {reference : Nat}
    {before after : List Int} (ok : call caller helper pc target reference before after = true)
    (lr : Int) :
    ∃ id name iface body callee signature impl raw,
      functionBody caller = some (id,name,iface,body,near reference) ∧
      functionBody helper = some (reference,callee,signature,impl,1::probe) ∧
      (body.drop 80).take 24 = words Relocation.original ∧
      (impl.drop 80).take 4 = little 4 0x9b117c00 ∧
      after[2]? = some raw ∧ Branches.direct (pc+8) raw target lr false = some (target,lr) := by
  unfold call at ok
  split at ok
  · rename_i id name iface body refs symbol callee signature impl fixups src dst
    obtain ⟨bytes,valid⟩ := Bool.and_eq_true_iff.mp ok
    obtain ⟨_,_,ref,probeOk,code,mul⟩ := of_decide_eq_true bytes
    obtain ⟨same,original,raw,field,result,_,_,jump⟩ := Relocation.checked valid lr
    have eq : symbol = reference := by omega
    rw [ref] at src
    rw [eq,probeOk] at dst
    rw [original] at code
    exact ⟨id,name,iface,body,callee,signature,impl,raw,src,dst,code,mul,by rw [result]; rfl,jump⟩
  · contradiction

#print axioms resolved
end ObjectFile

namespace ObjectFile
open Package Replay Boundary Segments

-- Fetch the relaxed branch and the helper multiply from the same cold
-- Wasm image. The register agreement is required at the multiply, after
-- the intervening helper prologue has executed.
theorem loadedCall {record : Record} {root runtime : Bytes}
    {files : List (Bytes × Bytes)} {bodies object : Pass} {link : Bytes → Bytes}
    {limit start pc target reference : Nat} {loads : List Load}
    {caller helper : Bytes} {before : List Int}
    (cold : matchesBuild record root files bodies object link)
    (layout : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (site : Elf.backed loads pc 24) (dest : Elf.backed loads target 84)
    (checked : call caller helper (base+pc : Nat) (base+target : Nat) reference before
      ((Linked.slice (fileWord record.elf) pc 6).map Int.ofNat) = true)
    (mul : fileWord record.elf (target+80) = 0x9b117c00)
    (lr : Int) (state : Calls.State) (bank : Frame.Bank) (fuel : Frame.Word)
    (stack : RegisterStack.Stack) (agree : ∀ r, r < 31 → bank (8*r) = state.regs r) :
    ∃ mem next final, init runtime record.wasm (fun _ => 0) = some mem ∧
      Branches.direct ((base+pc : Nat)+8 : Int) (fetch mem (base+pc+8))
        (base+target : Nat) lr false = some (Int.ofNat (base+target),lr) ∧
      Calls.step (fetch mem (base+target+80)) state = some next ∧
      RegisterStack.Runs productBytes (Frame.enter bank fuel) stack final stack ∧
      final 0 = fuel ∧ next.pc = state.pc+4 ∧ next.mem = state.mem ∧
      (∀ r, r < 31 → Frame.commit bank final (8*r) = next.regs r) := by
  obtain ⟨_,_,_,_,_,_,_,raw,_,_,_,_,word,jump⟩ := resolved checked lr
  change some (Int.ofNat (fileWord record.elf (pc+8))) = some raw at word
  cases Option.some.inj word
  obtain ⟨mem,loaded,read⟩ := instructions cold (Segments.extent (by decide) (Nat.zero_le _) (Elf.parts.mp layout).2.1).2.1 pack
  have branch := read pc 6 2 (Elf.range layout site) (by decide)
  have body := read target 21 20 (Elf.range layout dest) (by decide)
  rw [← cold.2.2.2.2] at branch body
  obtain ⟨next,final,step,run,gas,advance,frame,_,_,regs⟩ := productStep state bank fuel stack agree
  refine ⟨mem,next,final,loaded,?_,?_,run,gas,advance,frame,regs⟩
  · rw [show 8 = 4*2 by decide,branch]
    exact jump
  · rw [show 80 = 4*20 by decide,body]
    rw [show 4*20 = 80 by decide,mul]
    exact step

#print axioms loadedCall
end ObjectFile

namespace ObjectFile
open Flags Calls

-- This prefix ends immediately before the multiply, after the caller
-- has pushed its return address and the helper has reloaded both inputs.
def toMultiply := product.take 33

theorem operands (a b fp ret : W) (cells : Cells) :
    ∃ s, run toMultiply (start 512160 a b fp ret cells) = some s ∧
      s.pc = base + 192752 ∧ s.regs 0 = a ∧ s.regs 17 = b ∧
      s.mem (stack-112) = base + 512264 := by
  simp [toMultiply, product, start, step, run, put, store, base, stack, Branches.displacement]

def spill (s : State) : Frame.Bank := fun p => s.regs (p/8)

theorem productRun (a b fp ret : W) (cells : Cells) (fuel : Frame.Word)
    (values : RegisterStack.Stack) :
    ∃ s next final, run toMultiply (start 512160 a b fp ret cells) = some s ∧
      s.pc = base + 192752 ∧ step 0x9b117c00 s = some next ∧
      RegisterStack.Runs Segments.productBytes (Frame.enter (spill s) fuel) values final values ∧
      final 0 = fuel ∧ next.pc = base + 192756 ∧ next.mem = s.mem ∧
      Frame.commit (spill s) final 0 = a*b ∧
      (∀ r, r < 31 → Frame.commit (spill s) final (8*r) = next.regs r) := by
  obtain ⟨s,ran,pc,leftArg,rightArg,_⟩ := operands a b fp ret cells
  have agree : ∀ r, r < 31 → spill s (8*r) = s.regs r := by
    intro r _
    unfold spill
    rw [show 8*r/8 = r by omega]
  obtain ⟨next,final,mul,body,gas,advance,frame,_,_,regs⟩ :=
    Segments.productStep s _ fuel values agree
  refine ⟨s,next,final,ran,pc,mul,body,gas,by rw [advance,pc]; rfl,frame,?_,regs⟩
  rw [show 0 = 8*(0:Nat) by decide,regs 0 (by decide)]
  simp [step] at mul
  subst next
  simp [put,leftArg,rightArg]

#print axioms operands
#print axioms productRun
end ObjectFile

namespace ObjectFile
open Flags Calls

theorem append (p q : Path) (s : State) :
    run (p ++ q) s = (run p s).bind (run q) := by
  induction p generalizing s with
  | nil => rfl
  | cons row p ih =>
    obtain ⟨addr,w⟩ := row
    simp only [List.cons_append,run]
    split
    · cases step w s <;> simp [ih]
    · rfl

-- Restore only the register written by this fragment and advance the PC.
def resume (s : State) (locals : Frame.Bank) : State :=
  put {s with pc := s.pc+4} 0 (Frame.commit (spill s) locals 0)

theorem mixed (a b fp ret : W) (cells : Cells) (q : W) (fuel : Frame.Word)
    (values : RegisterStack.Stack) (safe : executable ret) (out : outside q) :
    ∃ s final, run toMultiply (start 512160 a b fp ret cells) = some s ∧
      s.pc = base + 192752 ∧
      RegisterStack.Runs Segments.productBytes (Frame.enter (spill s) fuel) values final values ∧
      final 0 = fuel ∧
      (run (product.drop 34) (resume s final)).map (observe q) =
        some (a*b,ret,stack+8,fp,ret,cells q) := by
  obtain ⟨s,next,final,ran,pc,mul,body,gas,_,_,_,agree⟩ := productRun a b fp ret cells fuel values
  have restores : resume s final = next := by
    have x0 := agree 0 (by decide)
    simp [step] at mul
    subst next
    simp [put] at x0
    simp [resume,x0]
  refine ⟨s,final,ran,pc,body,gas,?_⟩
  rw [restores]
  have result := multiply a b fp ret cells q safe out
  unfold Calls.call at result
  have splitPath : product = toMultiply ++ (192752,0x9b117c00)::product.drop 34 := by decide +kernel
  rw [splitPath,append,ran] at result
  simpa only [Option.bind_some,run,pc,show (192752 : W) = BitVec.ofNat 64 192752 by rfl,
    ite_true,mul] using result

#print axioms append
#print axioms mixed
end ObjectFile
