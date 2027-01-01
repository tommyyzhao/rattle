-- SPDX-License-Identifier: Apache-2.0
-- Execute the fast return path from the actual library record. Addresses
-- come from the linked path, but the opcodes are read from the object.
namespace Helper
open Package Boundary Calls Flags ObjectFile

inductive Op where
  | sub | mul
  deriving DecidableEq

def address : Op → Nat
  | .sub => 192528
  | .mul => 192672

def pathFor : Op → Path
  | .sub => (difference.drop 18).take 23
  | .mul => (product.drop 18).take 23

def result : Op → W → W → W
  | .sub => fun a b => a-b
  | .mul => fun a b => a*b

def label (op : Op) : Bytes :=
  ("core::num::unsigned::arithmetic::impl-u64::wrapping_" ++
    (match op with | .mul => "mul" | .sub => "sub")).toUTF8.data.toList.map UInt8.toNat

def decode (op : Op) (code : Bytes) : Path :=
  (pathFor op).map fun row => (row.1,fileWord code (row.1-address op))

def inspect (op : Op) (helper : Bytes) (id : Nat) : Option Path := do
  let (ref,name,_,code,refs) ← functionBody helper
  guard (ref = id ∧ name = label op ∧ refs = 1::probe ∧ code.length = 116)
  let p := decode op code
  guard (p = pathFor op)
  return p

theorem exactPath {op : Op} {helper : Bytes} {id : Nat} {p : Path}
    (ok : inspect op helper id = some p) :
    p = pathFor op ∧ ∃ iface code, functionBody helper = some (id,label op,iface,code,1::probe) ∧
      code.length = 116 ∧ ∀ row ∈ p, address op ≤ row.1 ∧
        row.1-address op+4 ≤ code.length ∧ fileWord code (row.1-address op) = row.2 := by
  simp only [inspect,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨ref,name,iface,code,refs⟩,h,_,header,_,path,e⟩ := ok
  simp [guard] at header path e
  obtain ⟨rfl,rfl,rfl,len⟩ := header
  subst p
  refine ⟨path,iface,code,h,len,?_⟩
  rw [path]
  intro row mem
  have bounds : ∀ k : Op, (pathFor k).all (fun r =>
      decide (address k ≤ r.1 ∧ r.1-address k+4 ≤ 116)) := by
    intro k
    cases k <;> decide +kernel
  have range := of_decide_eq_true (List.all_eq_true.mp (bounds op) row mem)
  unfold decode at path
  conv at path => rhs; rw [← List.map_id (pathFor op)]
  exact ⟨range.1,len.symm ▸ range.2,congrArg Prod.snd (List.map_eq_map_iff.mp path row mem)⟩

set_option maxRecDepth 4096
set_option maxHeartbeats 1500000

-- At the standalone ABI entry only these four slots are written.
def untouched (q : W) : Prop := q ≠ stack ∧ q ∉ ([8,32,40,48] : List W).map (fun off => stack-off)

theorem returns (op : Op) (a b fp ret : W) (cells : Cells) (q : W)
    (safe : executable ret) (out : untouched q) :
    Calls.call (pathFor op) (address op) a b fp ret cells q =
      some (result op a b,ret,stack+8,fp,ret,cells q) := by
  unfold executable at safe
  simp [untouched,stack] at out
  cases op <;>
    simp [Calls.call,pathFor,address,result,difference,product,start,step,run,put,store,
      observe,Calls.base,stack,executable,safe] <;> grind

#print axioms exactPath
#print axioms returns
end Helper

namespace Helper
open Package Boundary Calls Flags

-- Do not silently turn a missing helper or a failed return into a value.
def invoke (op : Op) (helper : Bytes) (id : Nat) (a b : W) : Option W := do
  let p ← inspect op helper id
  let final ← run p (start (address op) a b 0 Calls.base (fun _ => 0))
  return final.regs 0

theorem contract {op : Op} {helper : Bytes} {id : Nat} {p : Path}
    (ok : inspect op helper id = some p) (a b : W) :
    invoke op helper id a b = some (result op a b) := by
  have h := returns op a b 0 Calls.base (fun _ => 0) 0 (by decide +kernel)
    (by simp [untouched,stack])
  unfold Calls.call at h
  obtain ⟨s,ran,obs⟩ := Option.map_eq_some_iff.mp h
  have val := congrArg Prod.fst obs
  rw [(exactPath ok).1] at ok
  simpa only [invoke,ok,bind,Option.bind,ran,pure] using congrArg (fun v => some v) (show s.regs 0 = result op a b from val)

-- The existing MIR evaluator uses total environments. Prove independence
-- from every choice of default, and expose success separately.
def environment (op : Op) (helper : Bytes) (fallback : Nat → W → W → W)
    (id : Nat) (a b : W) : W :=
  (invoke op helper id a b).getD (fallback id a b)

theorem definedAt {op : Op} {helper : Bytes} {id : Nat} {p : Path}
    (ok : inspect op helper id = some p) (fallback : Nat → W → W → W) (a b : W) :
    environment op helper fallback id a b = result op a b := by
  simp [environment,contract ok]

theorem inPath (op : Op) (r : Nat × Nat) (mem : r ∈ pathFor op) :
    r ∈ (match op with | .mul => product | .sub => difference) := by
  cases op <;> exact List.mem_of_mem_drop (List.mem_of_mem_take mem)

theorem fromElf {op : Op} {helper file : Bytes} {id : Nat} {p : Path}
    {loads : List Segments.Load} (ok : inspect op helper id = some p)
    (paths : ∀ trace ∈ [difference,product,left,right],
      LoadedCalls.check loads trace (LoadedCalls.snapshot file trace)) :
    ∃ iface code, ObjectFile.functionBody helper = some (id,label op,iface,code,1::ObjectFile.probe) ∧
      ∀ row ∈ p, Elf.backed loads row.1 4 ∧
        fileWord code (row.1-address op) = fileWord file row.1 ∧ fileWord file row.1 = row.2 := by
  obtain ⟨eq,iface,code,h,_,valid⟩ := exactPath ok
  refine ⟨iface,code,h,?_⟩
  intro row mem
  have word := (valid row mem).2.2
  rw [eq] at mem
  have sub := inPath op row mem
  obtain ⟨backed,same⟩ := LoadedCalls.checked (paths _ (by cases op <;> simp)) row sub
  exact ⟨backed,word.trans same.symm,same⟩

#print axioms contract
#print axioms definedAt
#print axioms inPath
#print axioms fromElf
end Helper

namespace Helper
open Package Replay Boundary Flags Calls

-- The packed call, the loaded interpreter path, and the path with one
-- Wasm register fragment agree without a supplied arithmetic contract.
theorem replay {record : Record} {root runtime compiler : Bytes} {files : List (Bytes × Bytes)}
    {bodies object : Pass} {link : Bytes → Bytes} {entry limit : Nat} {loads : List Segments.Load}
    {caller helper : Bytes} {reference : Nat} {before : List Int} {p : Path}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (entry,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (paths : ∀ trace ∈ [difference,product,left,right],
      LoadedCalls.check loads trace (LoadedCalls.snapshot record.elf trace))
    (chosen : ObjectIndex.select compiler record.object ObjectIndex.label = some caller)
    (witness : BodyFile.check compiler record.bodies caller helper
      (Package.base+512240 : Nat) (Package.base+192672 : Nat) reference before
      ((Linked.slice (fileWord record.elf) 512240 6).map Int.ofNat))
    (verified : inspect .mul helper reference = some p) :
    ∃ r ram, ObjectIndex.select compiler (object root files) ObjectIndex.label = some caller ∧
      BodyFile.resolve compiler (bodies root files) caller = some r ∧
      init runtime record.wasm (fun _ => 0) = some ram ∧
      (∀ row ∈ p, Elf.backed loads row.1 4 ∧ fileWord record.elf row.1 = row.2) ∧
      ∀ (fallback : Nat → Nat) (other : Nat → W → W → W)
        (a b fp ret : W) (cells : Cells) (q : W) (fuel : Frame.Word) (values : RegisterStack.Stack),
        executable ret → outside q →
        invoke .mul helper reference a b = some (a*b) ∧
        BodySymbol.evaluate (environment .mul helper other) (BodyFile.encode r) reference a b =
          some (a*b) ∧
        call (readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) product)
          512160 a b fp ret cells q = some (a*b,ret,stack+8,fp,ret,cells q) ∧
        ∃ s final, run ObjectFile.toMultiply (start 512160 a b fp ret cells) = some s ∧
          s.pc = Calls.base + 192752 ∧
          RegisterStack.Runs Segments.productBytes (Frame.enter (ObjectFile.spill s) fuel) values final values ∧
          final 0 = fuel ∧
          (run (product.drop 34) (ObjectFile.resume s final)).map (observe q) =
            some (a*b,ret,stack+8,fp,ret,cells q) := by
  have checked := fun other => ObjectIndex.product cold elf pack paths chosen witness
    (environment .mul helper other) (definedAt verified other)
  obtain ⟨r,ram,selected,found,loaded,_⟩ := checked (fun _ _ _ => 0)
  obtain ⟨_,_,_,same⟩ := fromElf verified paths
  refine ⟨r,ram,selected,found,loaded,fun row h => ⟨(same row h).1,(same row h).2.2⟩,?_⟩
  intro fallback other a b fp ret cells q fuel values safe out
  obtain ⟨r',ram',_,found',loaded',action⟩ := checked other
  rw [found] at found'
  rw [loaded] at loaded'
  cases found'
  cases loaded'
  obtain ⟨value,eval,runEq⟩ := action fallback a b fp ret cells q safe out
  obtain ⟨mem,initEq,exec⟩ := LoadedCalls.calls cold elf pack paths
  rw [loaded] at initEq
  cases initEq
  have actual := exec fallback .mul a b fp ret cells q safe out
  have eq : value = a*b := congrArg Prod.fst (Option.some.inj (runEq.symm.trans actual))
  subst value
  exact ⟨contract verified a b,eval,runEq,ObjectFile.mixed a b fp ret cells q fuel values safe out⟩

#print axioms replay
end Helper

namespace Helper
open Calls Flags

set_option maxRecDepth 4096
set_option maxHeartbeats 2000000

-- The guard compares the proposed frame bottom with X15 as signed
-- integers. Other live inputs and memory are arbitrary. The last
-- branch consumes the saved return address from the incoming stack.
theorem frame {op : Op} {helper : Package.Bytes} {id : Nat} {p : Path}
    (ok : inspect op helper id = some p) (s : State)
    (pc : s.pc = base + BitVec.ofNat 64 (address op))
    (guardOk : (s.regs 15).toInt ≤ ((s.regs 4)-104).toInt)
    (safe : executable (s.mem (s.regs 4))) :
    ∃ t, run p s = some t ∧ t.pc = s.mem (s.regs 4) ∧ t.regs 4 = (s.regs 4)+8 ∧
      t.regs 0 = result op (s.regs 7) (s.regs 6) ∧
      (∀ r, r ∉ [0,4,16,17] → t.regs r = s.regs r) ∧
      (∀ q, q ∉ ([8,32,40,48] : List W).map (fun off => (s.regs 4)-off) → t.mem q = s.mem q) := by
  rw [(exactPath ok).1]
  unfold executable at safe
  simp [BitVec.sub_eq_add_neg] at guardOk
  cases op <;>
    simp [pathFor,address,result,difference,product,step,run,put,store,base,
      pc,executable,safe,guardOk,BitVec.sub_eq_add_neg,BitVec.add_assoc] <;> grind

#print axioms frame
end Helper

namespace Helper
open Calls Flags
set_option maxRecDepth 4096
set_option maxHeartbeats 2000000

-- A skipped probe or a rejected indirect return cannot be counted as
-- completion of this fast path. No claim about the slow path is needed.
theorem fastOnly (op : Op) (s : State)
    (pc : s.pc = base + BitVec.ofNat 64 (address op)) :
    (run (pathFor op) s).isSome = true ↔
      (s.regs 15).toInt ≤ (s.regs 4-104).toInt ∧ executable (s.mem (s.regs 4)) := by
  by_cases g : (s.regs 15).toInt ≤ ((s.regs 4).toInt + -104).bmod 18446744073709551616 <;>
    by_cases e : executable (s.mem (s.regs 4)) <;>
    cases op <;>
    simp [pathFor,address,difference,product,step,run,put,store,base,pc,e,g,
      BitVec.sub_eq_add_neg,BitVec.add_assoc] <;> grind

#print axioms fastOnly
end Helper

namespace Helper
open Calls Flags

-- Both implementations may return to the scheduler at the probe. The
-- conditional itself has already executed, so the charge is eight.
theorem probeExit (op : Op) (s : State)
    (pc : s.pc = base + BitVec.ofNat 64 (address op))
    (slow : ¬ (s.regs 15).toInt ≤ (s.regs 4-104).toInt) :
    ((pathFor op).take 8).length = 8 ∧
      ∃ t, run ((pathFor op).take 8) s = some t ∧ t.pc = s.pc+32 ∧
        t.regs 4 = s.regs 4 ∧ t.regs 5 = s.regs 4-8 ∧ t.regs 0 = s.regs 4-104 ∧
        t.mem = fun q => if s.regs 4-8 = q then s.regs 5 else s.mem q := by
  have skip : ¬ (s.regs 15).toInt ≤ ((s.regs 4).toInt + -104).bmod 18446744073709551616 := by
    simpa [BitVec.sub_eq_add_neg] using slow
  cases op <;>
    simp [pathFor,address,difference,product,step,run,put,store,base,pc,skip,
      BitVec.sub_eq_add_neg,BitVec.add_assoc]

#print axioms probeExit
end Helper
