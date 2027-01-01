-- SPDX-License-Identifier: Apache-2.0
namespace BodySymbol
open Package VersionBlock ObjectFile

-- The full bodies file has two optional packed functions in each Defined
-- row. Only the second includes executable MIR. Keep the packets opaque.
def signature : Bytes → Option (Option Bytes × Bytes)
  | 0::tail => some (none,tail)
  | 1::tail => do
    let (value,rest) ← field (word 4) tail
    return (some value,rest)
  | _ => none

def encodeSignature : Option Bytes → Bytes
  | none => [0]
  | some value => [1] ++ little 4 value.length ++ value

theorem header {xs rest : Bytes} {value : Option Bytes}
    (ok : signature xs = some (value,rest)) :
    xs = encodeSignature value ++ rest := by
  match xs with
  | [] | (_+2)::_ => contradiction
  | 0::tail =>
    simp [signature] at ok
    obtain ⟨rfl,rfl⟩ := ok
    rfl
  | 1::tail =>
    simp only [signature,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨⟨v,t⟩,hv,h⟩ := ok
    simp at h
    obtain ⟨rfl,rfl⟩ := h
    rw [sized (emit:=little 4) (fun h => (invert 4 h).1) hv]
    simp [encodeSignature]

structure Definition where
  id : Nat
  name : Bytes
  sig : Option Bytes
  source : Bytes
  deriving DecidableEq

def encode (d : Definition) := little 8 d.id ++ lengthBytes d.name.length ++ d.name ++
  encodeSignature d.sig ++ [1] ++ little 4 d.source.length ++ d.source

-- Stop at Summary. Require a present source, even for a row with a header.
def parse (xs : Bytes) : Option (Definition × Bytes) := do
  let (id,a) ← word 8 xs
  let (name,b) ← field readLength a
  let (sig,c) ← signature b
  let 1::tail := c | none
  let (source,rest) ← field (word 4) tail
  return (⟨id,name,sig,source⟩,rest)

theorem exactDefinition {xs rest : Bytes} {d : Definition}
    (ok : parse xs = some (d,rest)) : xs = encode d ++ rest := by
  simp only [parse,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨id,a⟩,hi,h⟩ := ok
  obtain ⟨⟨name,b⟩,hn,h⟩ := h
  obtain ⟨⟨sig,c⟩,hs,h⟩ := h
  match c with
  | [] | 0::_ | (_+2)::_ => contradiction
  | 1::tail =>
    simp only [Option.bind_eq_some_iff] at h
    obtain ⟨⟨v,r⟩,hv,he⟩ := h
    simp at he
    obtain ⟨rfl,rfl⟩ := he
    dsimp only at hn hs
    rw [(invert 8 hi).1,sized (emit:=lengthBytes) (fun h => (canonicalLength h).1) hn,
      header hs,sized (emit:=little 4) (fun h => (invert 4 h).1) hv]
    simp [encode]

#print axioms header
#print axioms exactDefinition
end BodySymbol

namespace BodySymbol
open Package VersionBlock ObjectFile

def binds (body object : Bytes) (d : Definition) : Bool :=
  match parse body, functionBody object with
  | some (row,_), some (id,name,_,_,_) =>
    decide (row = d ∧ d.id = id ∧ d.name = name ∧ d.source ≠ [])
  | _, _ => false

theorem identity {body object : Bytes} {d : Definition} (ok : binds body object d) :
    ∃ summary iface code refs,
      body = encode d ++ summary ∧
      object = [0] ++ little 8 d.id ++ lengthBytes d.name.length ++ d.name ++
        little 4 iface.length ++ iface ++ [0] ++ little 4 code.length ++ code ++ refs ∧
      d.source ≠ [] ∧ functionBody object = some (d.id,d.name,iface,code,refs) := by
  unfold binds at ok
  split at ok
  · rename_i row summary id name iface code refs h k
    obtain ⟨rfl,rfl,rfl,nonempty⟩ := of_decide_eq_true ok
    exact ⟨summary,iface,code,refs,exactDefinition h,exactBody k,nonempty,k⟩
  · contradiction

-- Offsets and extents come from sequential readers, not a substring search.
structure Slice where
  offset : Nat
  size : Nat

def content (s : Slice) (xs : Bytes) := (xs.drop s.offset).take s.size

theorem captured {record : Replay.Record} {root : Bytes} {files : List (Bytes × Bytes)}
    {bodies object : Replay.Pass} {link : Bytes → Bytes} {source target : Slice} {d : Definition}
    (cold : Replay.matchesBuild record root files bodies object link)
    (ok : binds (content source record.bodies) (content target record.object) d) :
    ∃ summary iface code refs,
      content source (bodies root files) = encode d ++ summary ∧
      functionBody (content target (object root files)) = some (d.id,d.name,iface,code,refs) ∧
      d.source ≠ [] := by
  rw [cold.2.2.1,cold.2.2.2.1] at ok
  obtain ⟨summary,iface,code,refs,h,_,nonempty,k⟩ := identity ok
  exact ⟨summary,iface,code,refs,h,k,nonempty⟩

#print axioms identity
#print axioms captured
end BodySymbol

namespace BodySymbol
open Package VersionBlock ObjectFile

-- Canonical packed MIR subset (compiler/mir/src/{raw,pack,item,body,rvalue}.rt).
-- All list counts below fit the short count+1 form. The empty list is [0].
def packet (items : List Bytes) : Bytes :=
  if items.isEmpty then [0] else [items.length+1] ++ little 4 items.flatten.length ++ items.flatten

def u64 : Bytes := [6,3]
def copyLocal (i : Nat) : Bytes := [0,i]

-- Non-generic function with two u64 arguments, result in local 2.
-- The remaining eight scratch locals have the baseline frontend layout.
def binary (target : Nat) : Bytes :=
  let parameters := packet [u64,u64]
  let variables := packet [u64,[5],[5],[2],[6,2],[0],[4],[5],[5]]
  let call := [4,2,0] ++ little 8 target ++ [0] ++ packet [copyLocal 0,copyLocal 1]
  let ret := [13] ++ copyLocal 2
  [0,0] ++ parameters ++ u64 ++ variables ++ [0] ++ packet [call,ret]

def direct (body object : Bytes) (target : Nat) : Bool :=
  match parse body with
  | some (d,_) => binds body object d && decide (d.source = binary target)
  | none => false

theorem targetUnique {body object : Bytes} {a b : Nat}
    (first : direct body object a) (second : direct body object b)
    (ha : a < 2^64) (hb : b < 2^64) : a = b := by
  unfold direct at first second
  cases h : parse body with
  | none => simp [h] at first
  | some pair =>
    obtain ⟨d,tail⟩ := pair
    simp only [h,Bool.and_eq_true,decide_eq_true_eq] at first second
    have eq := first.2.symm.trans second.2
    simp [binary,packet,copyLocal,u64,little] at eq
    omega

-- A single ID flows from the packed function reference through the Near
-- relocation and the definition of the helper selected by the linker.
def productCall (body caller helper : Bytes) (pc target : Int) (reference : Nat)
    (before after : List Int) :=
  direct body caller reference && ObjectFile.call caller helper pc target reference before after

theorem linked {body caller helper : Bytes} {pc target : Int} {reference : Nat}
    {before after : List Int} (ok : productCall body caller helper pc target reference before after)
    (lr : Int) :
    ∃ d summary iface code name sig impl raw,
      body = encode d ++ summary ∧ d.source = binary reference ∧
      functionBody caller = some (d.id,d.name,iface,code,near reference) ∧
      functionBody helper = some (reference,name,sig,impl,1::probe) ∧
      (impl.drop 80).take 4 = little 4 0x9b117c00 ∧
      after[2]? = some raw ∧ Branches.direct (pc+8) raw target lr false = some (target,lr) := by
  obtain ⟨mir,obj⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨id,callerName,iface,code,name,sig,impl,raw,h,k,_,mul,inst,jump⟩ := resolved obj lr
  unfold direct at mir
  split at mir
  · rename_i d summary accepted
    obtain ⟨matchesRow,bytes⟩ := Bool.and_eq_true_iff.mp mir
    obtain ⟨_,_,_,_,_,_,_,fn⟩ := identity matchesRow
    rw [h] at fn
    simp only [Option.some.injEq,Prod.mk.injEq] at fn
    rw [fn.1,fn.2.1] at h
    exact ⟨d,summary,iface,code,name,sig,impl,raw,exactDefinition accepted,
      of_decide_eq_true bytes,h,k,mul,inst,jump⟩
  · contradiction

#print axioms targetUnique
#print axioms linked
end BodySymbol

namespace BodySymbol
open Package Replay Boundary Flags Calls

-- Semantics of the exact packed Call/Return shape. The environment
-- supplies the contract of the directly referenced library function.
def evaluate (env : Nat → W → W → W) (body : Bytes) (id : Nat) (a b : W) : Option W := do
  let (d,_) ← parse body
  guard (d.source = binary id)
  return env id a b

theorem product {record : Record} {root runtime : Bytes} {files : List (Bytes × Bytes)}
    {bodies object : Pass} {link : Bytes → Bytes} {start limit : Nat} {loads : List Segments.Load}
    {source caller : Slice} {helper : Bytes} {reference : Nat} {before : List Int}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (paths : ∀ p ∈ [difference,Calls.product,left,right],
      LoadedCalls.check loads p (LoadedCalls.snapshot record.elf p))
    (witness : productCall (content source record.bodies) (content caller record.object) helper
      (Package.base+512240 : Nat) (Package.base+192672 : Nat) reference before
      ((Linked.slice (fileWord record.elf) 512240 6).map Int.ofNat))
    (env : Nat → W → W → W) (contract : ∀ a b, env reference a b = a*b) :
    ∃ ram name sig impl, init runtime record.wasm (fun _ => 0) = some ram ∧
      ObjectFile.functionBody helper = some (reference,name,sig,impl,1::ObjectFile.probe) ∧
      ∀ (fallback : Nat → Nat) (a b fp ret : W) (cells : Cells) (q : W),
        executable ret → outside q →
        ∃ value, evaluate env (content source (bodies root files)) reference a b = some value ∧
          call (readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) Calls.product)
            512160 a b fp ret cells q = some (value,ret,stack+8,fp,ret,cells q) := by
  obtain ⟨ram,loaded,run⟩ := LoadedCalls.calls cold elf pack paths
  obtain ⟨_,_,_,_,name,sig,impl,_,_,_,_,binding,_⟩ := linked witness 0
  refine ⟨ram,name,sig,impl,loaded,binding,?_⟩
  intro fallback a b fp ret cells q safe out
  refine ⟨a*b,?_,run fallback .mul a b fp ret cells q safe out⟩
  rw [← cold.2.2.1]
  have mir := (Bool.and_eq_true_iff.mp witness).1
  unfold direct at mir
  split at mir
  · rename_i d summary decoded
    have code := of_decide_eq_true (Bool.and_eq_true_iff.mp mir).2
    simp [evaluate,decoded,code,contract,guard]
  · contradiction

#print axioms product
end BodySymbol
