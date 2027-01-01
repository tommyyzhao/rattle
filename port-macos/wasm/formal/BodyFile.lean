-- SPDX-License-Identifier: Apache-2.0
namespace BodyFile
open Package VersionBlock ObjectFile

-- StoredSource ends with three Boolean hints, an optional u32 size,
-- the u32 loop depth, and a length-prefixed references packet.
def summary : Bytes → Option (Bytes × Bytes)
  | a::b::c::tag::xs => do
    guard (a < 2 ∧ b < 2 ∧ c < 2 ∧ tag < 2)
    let n := 4+4*tag
    guard (n ≤ xs.length)
    let (refs,rest) ← field (word 4) (xs.drop n)
    return ([a,b,c,tag] ++ xs.take n ++ little 4 refs.length ++ refs,rest)
  | _ => none

theorem summaryBytes {xs part rest : Bytes} (ok : summary xs = some (part,rest)) :
    xs = part ++ rest := by
  match xs with
  | [] | [_] | [_,_] | [_,_,_] => contradiction
  | a::b::c::tag::tail =>
    simp only [summary,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨_,_,_,_,⟨refs,t⟩,h,e⟩ := ok
    simp at e
    obtain ⟨rfl,rfl⟩ := e
    have eq := sized (emit:=little 4) (fun h => (invert 4 h).1) h
    have cover := List.take_append_drop (4+4*tag) tail
    rw [eq] at cover
    simpa only [List.append_assoc,List.cons_append,List.nil_append] using
      congrArg (fun bs => [a,b,c,tag] ++ bs) cover.symm

structure Row where
  id : Nat
  name : Bytes
  sig : Option Bytes
  source : Option (Bytes × Bytes)
  deriving DecidableEq

def source : Bytes → Option (Option (Bytes × Bytes) × Bytes)
  | 0::tail => some (none,tail)
  | 1::tail => do
    let (packet,a) ← field (word 4) tail
    let (info,rest) ← summary a
    return (some (packet,info),rest)
  | _ => none

def encodeSource : Option (Bytes × Bytes) → Bytes
  | none => [0]
  | some (packet,info) => [1] ++ little 4 packet.length ++ packet ++ info

theorem sourceBytes {xs rest : Bytes} {value : Option (Bytes × Bytes)}
    (ok : source xs = some (value,rest)) : xs = encodeSource value ++ rest := by
  match xs with
  | [] | (_+2)::_ => contradiction
  | 0::_ =>
    simp [source] at ok
    obtain ⟨rfl,rfl⟩ := ok
    rfl
  | 1::tail =>
    simp only [source,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨⟨v,t⟩,hv,⟨info,u⟩,hi,h⟩ := ok
    simp at h
    obtain ⟨rfl,rfl⟩ := h
    dsimp only at hi
    rw [sized (emit:=little 4) (fun h => (invert 4 h).1) hv,summaryBytes hi]
    simp [encodeSource]

def row (xs : Bytes) : Option (Row × Bytes) := do
  let (id,a) ← word 8 xs
  let (name,b) ← field readLength a
  let (sig,c) ← BodySymbol.signature b
  let (body,rest) ← source c
  return (⟨id,name,sig,body⟩,rest)

def encode (r : Row) := little 8 r.id ++ lengthBytes r.name.length ++ r.name ++
  BodySymbol.encodeSignature r.sig ++ encodeSource r.source

theorem rowBytes {xs rest : Bytes} {r : Row} (ok : row xs = some (r,rest)) :
    xs = encode r ++ rest := by
  simp only [row,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨id,a⟩,hi,⟨name,b⟩,hn,⟨sig,c⟩,hs,⟨body,t⟩,hb,h⟩ := ok
  simp at h
  obtain ⟨rfl,rfl⟩ := h
  dsimp only at hn hs hb
  rw [(invert 8 hi).1,sized (emit:=lengthBytes) (fun h => (canonicalLength h).1) hn,
    BodySymbol.header hs,sourceBytes hb]
  simp [encode]

#print axioms summaryBytes
#print axioms sourceBytes
#print axioms rowBytes
end BodyFile

namespace BodyFile
open Package VersionBlock ObjectFile

def many : Nat → Bytes → Option (List Row × Bytes)
  | 0,xs => some ([],xs)
  | n+1,xs => do
    let (r,a) ← row xs
    let (rs,b) ← many n a
    return (r::rs,b)

theorem coverage (n : Nat) {xs rest : Bytes} {rs : List Row}
    (ok : many n xs = some (rs,rest)) :
    rs.length = n ∧ xs = rs.flatMap encode ++ rest := by
  induction n generalizing xs rs with
  | zero =>
    simp [many] at ok
    obtain ⟨rfl,rfl⟩ := ok
    exact ⟨rfl,rfl⟩
  | succ n ih =>
    simp only [many,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨⟨r,a⟩,h,⟨tail,b⟩,ht,e⟩ := ok
    simp at e
    obtain ⟨rfl,rfl⟩ := e
    dsimp only at ht
    obtain ⟨len,eq⟩ := ih ht
    simp [rowBytes h,eq,len]

def entries (xs : Bytes) : Option (List Row × Bytes) := do
  let (count,a) ← readLength xs
  many count a

theorem directory {xs rest : Bytes} {rs : List Row} (ok : entries xs = some (rs,rest)) :
    xs = lengthBytes rs.length ++ rs.flatMap encode ++ rest := by
  simp only [entries,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨n,a⟩,hn,h⟩ := ok
  dsimp only at h
  obtain ⟨len,eq⟩ := coverage n h
  rw [(canonicalLength hn).1,len,eq,List.append_assoc]

-- Declarations, roots, foreign names and linked rows are separate lists.
-- Consume all four, keeping none of them eligible for selection.
def skip (one : Bytes → Option Bytes) : Nat → Bytes → Option Bytes
  | 0,xs => some xs
  | n+1,xs => (one xs).bind (skip one n)

def skipList (one : Bytes → Option Bytes) (xs : Bytes) : Option Bytes := do
  let (n,tail) ← readLength xs
  skip one n tail

def declaration (xs : Bytes) : Option Bytes := do
  let (_,a) ← word 8 xs
  let (_,b) ← field readLength a
  return (← field (word 4) b).2

def trailer (xs : Bytes) : Option Bytes := do
  let a ← skipList declaration xs
  let b ← skipList (fun ys => (word 8 ys).map Prod.snd) a
  let c ← skipList (fun ys => (field readLength ys).map Prod.snd) b
  return (← entries c).2

-- The caller supplies the compiler identifier, never a byte offset.
-- Check framing but leave checksum computations to readBodies.
def banner (compiler : Bytes) : Bytes :=
  [114,97,116,116,108,101,32] ++ compiler ++ [32,98,111,100,105,101,115,10]

def payload (compiler xs : Bytes) : Option Bytes := do
  guard (!compiler.isEmpty && compiler.all fun x => x != 10 && x != 32 && x < 256)
  let prefixBytes := banner compiler
  guard (xs.take prefixBytes.length = prefixBytes)
  let (versions,a) ← field (word 8) (xs.drop prefixBytes.length)
  guard (10 ≤ versions.length)
  let _ ← VersionBlock.parse (versions.take (versions.length-8))
  let (_,rest) ← word 12 a
  return rest

def footer (xs : Bytes) : Bool :=
  xs.length == 32 && (xs.drop 8).take 4 == [0,0,0,0] &&
    (xs.drop 20).take 4 == [0,0,0,0]

def readFile (compiler xs : Bytes) : Option (List Row) := do
  let (rs,rest) ← entries (← payload compiler xs)
  guard (footer (← trailer rest))
  return rs

theorem framed {compiler xs : Bytes} {rs : List Row} (ok : readFile compiler xs = some rs) :
    ∃ rest sums, payload compiler xs = some (lengthBytes rs.length ++ rs.flatMap encode ++ rest) ∧
      trailer rest = some sums ∧ footer sums := by
  simp only [readFile,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨data,hd,⟨rows,rest⟩,hr,sums,ht,u,valid,e⟩ := ok
  simp at e
  subst rs
  exact ⟨rest,sums,by rw [hd,directory hr],ht,by simpa [guard] using valid⟩

#print axioms coverage
#print axioms directory
#print axioms framed
end BodyFile

namespace BodyFile
open Package ObjectFile VersionBlock

def overlaps (id : Nat) (name : Bytes) (r : Row) := r.id == id || r.name == name

def unique (rs : List Row) (id : Nat) (name : Bytes) : Option Row := do
  let [r] := rs.filter (overlaps id name) | none
  guard (r.id = id ∧ r.name = name)
  return r

theorem isolated {rs : List Row} {id : Nat} {name : Bytes} {r : Row}
    (ok : unique rs id name = some r) :
    r.id = id ∧ r.name = name ∧ ∃ pre post, rs = pre ++ r::post ∧
      ∀ other ∈ pre ++ post, other.id ≠ id ∧ other.name ≠ name := by
  unfold unique at ok
  split at ok
  · rename_i x filtered
    by_cases both : x.id = id ∧ x.name = name
    · simp [both,guard] at ok
      subst r
      refine ⟨both.1,both.2,?_⟩
      clear both
      induction rs with
      | nil => contradiction
      | cons y ys ih =>
        rw [List.filter_cons] at filtered
        split at filtered
        · obtain ⟨rfl,empty⟩ := List.cons.inj filtered
          refine ⟨[],ys,rfl,?_⟩
          simpa [List.filter_eq_nil_iff,overlaps] using empty
        · rename_i no
          obtain ⟨pre,post,splitRows,away⟩ := ih filtered
          refine ⟨y::pre,post,by rw [splitRows]; rfl,?_⟩
          simp only [List.cons_append,List.mem_cons]
          intro z member
          rcases member with rfl|inside
          · simpa [overlaps] using no
          · exact away z inside
    · simp only [guard,ite_eq_right both] at ok; contradiction
  · contradiction

def resolve (compiler file caller : Bytes) : Option Row := do
  let rs ← readFile compiler file
  let (id,name,_,_,_) ← functionBody caller
  unique rs id name

theorem selected {compiler file caller : Bytes} {r : Row}
    (ok : resolve compiler file caller = some r) :
    ∃ (pre post : List Row) (rest sums iface code refs : Bytes),
      payload compiler file = some (lengthBytes (pre.length+1+post.length) ++
        pre.flatMap encode ++ encode r ++ post.flatMap encode ++ rest) ∧
      trailer rest = some sums ∧ footer sums ∧
      functionBody caller = some (r.id,r.name,iface,code,refs) ∧
      ∀ other ∈ pre ++ post, other.id ≠ r.id ∧ other.name ≠ r.name := by
  simp only [resolve,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨rs,h,⟨id,name,iface,code,refs⟩,obj,found⟩ := ok
  obtain ⟨rfl,rfl,pre,post,splitRows,away⟩ := isolated found
  obtain ⟨rest,sums,hd,tail,valid⟩ := framed h
  refine ⟨pre,post,rest,sums,iface,code,refs,?_,tail,valid,obj,away⟩
  rw [splitRows] at hd
  simpa [List.flatMap_append,List.append_assoc,show pre.length+(post.length+1) =
    pre.length+1+post.length by omega] using hd

#print axioms isolated
#print axioms selected
end BodyFile

namespace BodyFile
open Package VersionBlock ObjectFile

theorem envelope {compiler file data : Bytes} (ok : payload compiler file = some data) :
    ∃ prefixBytes, file = prefixBytes ++ data := by
  simp only [payload,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨_,_,_,_,⟨vs,tail⟩,versions,_,_,_,_,⟨limits,rest⟩,depth,h⟩ := ok
  simp at h
  subst data
  dsimp only at depth
  have span := sized (emit:=little 8) (fun h => (invert 8 h).1) versions
  have eq := List.take_append_drop (banner compiler).length file
  rw [span,(invert 12 depth).1] at eq
  exact ⟨file.take (banner compiler).length ++ (little 8 vs.length ++ vs) ++ little 12 limits,
    by simpa only [List.append_assoc] using eq.symm⟩

-- Derive the slice from the parser. The caller cannot supply an offset
-- into another packet, even when that packet contains a complete row.
theorem located {compiler file caller : Bytes} {r : Row}
    (ok : resolve compiler file caller = some r) :
    ∃ s : BodySymbol.Slice, s.offset+s.size ≤ file.length ∧
      BodySymbol.content s file = encode r := by
  obtain ⟨pre,post,rest,_,_,_,_,hd,_⟩ := selected ok
  obtain ⟨prefixBytes,eq⟩ := envelope hd
  let before := prefixBytes ++ lengthBytes (pre.length+1+post.length) ++ pre.flatMap encode
  let after := post.flatMap encode ++ rest
  have shape : file = before ++ encode r ++ after := by
    simpa only [before,after,List.append_assoc] using eq
  refine ⟨⟨before.length,(encode r).length⟩,?_,?_⟩
  · simp [shape]
  · simp [BodySymbol.content,shape,List.append_assoc]

def check (compiler file caller helper : Bytes) (pc target : Int) (reference : Nat)
    (before after : List Int) : Bool :=
  match resolve compiler file caller with
  | none => false
  | some r => BodySymbol.productCall (encode r) caller helper pc target reference before after

#print axioms envelope
#print axioms located
end BodyFile

namespace BodyFile
open Package Replay Boundary Flags Calls

-- The only application slice supplied here is on the object side.
theorem product {record : Record} {root runtime compiler : Bytes} {files : List (Bytes × Bytes)}
    {bodies object : Pass} {link : Bytes → Bytes} {start limit : Nat} {loads : List Segments.Load}
    {caller : BodySymbol.Slice} {helper : Bytes} {reference : Nat} {before : List Int}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (paths : ∀ p ∈ [difference,Calls.product,left,right],
      LoadedCalls.check loads p (LoadedCalls.snapshot record.elf p))
    (witness : check compiler record.bodies (BodySymbol.content caller record.object) helper
      (Package.base+512240 : Nat) (Package.base+192672 : Nat) reference before
      ((Linked.slice (fileWord record.elf) 512240 6).map Int.ofNat))
    (env : Nat → W → W → W) (contract : ∀ a b, env reference a b = a*b) :
    ∃ r ram, resolve compiler (bodies root files) (BodySymbol.content caller (object root files)) =
        some r ∧ init runtime record.wasm (fun _ => 0) = some ram ∧
      ∀ (fallback : Nat → Nat) (a b fp ret : W) (cells : Cells) (q : W),
        executable ret → outside q →
        ∃ value, BodySymbol.evaluate env (encode r) reference a b = some value ∧
          call (readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) Calls.product)
            512160 a b fp ret cells q = some (value,ret,stack+8,fp,ret,cells q) := by
  unfold check at witness
  split at witness
  · contradiction
  · rename_i r chosen
    obtain ⟨s,_,eq⟩ := located chosen
    rw [← eq] at witness
    obtain ⟨ram,_,_,_,loaded,_,run⟩ := BodySymbol.product cold elf pack paths witness env contract
    rw [← cold.2.2.1,← cold.2.2.2.1]
    rw [← cold.2.2.1,eq] at run
    exact ⟨r,ram,chosen,loaded,run⟩

#print axioms product
end BodyFile
