-- SPDX-License-Identifier: Apache-2.0
namespace ObjectIndex
open Package VersionBlock ObjectFile

-- Read a payload ending in a u32 length and its eight-byte checksum.
-- Truncated fields must fail before any Nat subtraction.
def back (xs : Bytes) : Option (Bytes × Bytes) := do
  guard (12 ≤ xs.length)
  let stop := xs.length-12
  let (n,_) ← word 4 (xs.drop stop)
  guard (n ≤ stop)
  let start := stop-n
  return (xs.take start,(xs.drop start).take n)

theorem span {xs left value : Bytes} (ok : back xs = some (left,value)) :
    ∃ sum : Bytes, sum.length = 8 ∧ xs = left ++ value ++ little 4 value.length ++ sum := by
  simp only [back,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨_,lo,⟨n,tail⟩,h,_,bound,e⟩ := ok
  simp [guard] at lo bound e
  obtain ⟨rfl,rfl⟩ := e
  obtain ⟨bytes,_⟩ := invert 4 h
  refine ⟨tail,?_,?_⟩
  · have len := congrArg List.length bytes
    simp [little] at len
    omega
  · rw [List.length_take,List.length_drop,Nat.min_eq_left (by omega),
      List.append_assoc,List.append_assoc,← bytes]
    have eq : xs.length-12 = xs.length-12-n+n := by omega
    conv => rhs; arg 2; arg 2; arg 1; rw [eq]
    rw [← List.drop_drop,List.take_append_drop,List.take_append_drop]

#print axioms span
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

-- The two lengths in the footer both count from the start of the footer.
-- Skip the head-length field only when reading the listing length.
def regions (xs : Bytes) : Option (Bytes × Bytes × Bytes) := do
  guard (24 ≤ xs.length)
  let endAt := xs.length-24
  let (front,listing) ← back (xs.take endAt ++ xs.drop (endAt+12))
  let (groups,index) ← back front
  return (groups,index,listing)

theorem regionsExact {xs groups index listing : Bytes}
    (ok : regions xs = some (groups,index,listing)) :
    ∃ first middle last : Bytes, first.length = 8 ∧ middle.length = 12 ∧ last.length = 8 ∧
      xs = groups ++ index ++ little 4 index.length ++ first ++ listing ++ middle ++
        little 4 listing.length ++ last := by
  simp only [regions,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨_,lo,⟨front,l⟩,hf,⟨g,i⟩,hg,e⟩ := ok
  simp [guard] at lo e
  obtain ⟨rfl,rfl,rfl⟩ := e
  obtain ⟨first,nf,eq⟩ := span hg
  obtain ⟨last,nl,eq'⟩ := span hf
  let stop := xs.length-24
  have len := congrArg List.length eq'
  simp [little,nl] at len
  have n : stop = (front ++ l).length := by simp [stop]; omega
  have same : xs.take stop = front ++ l := by
    have h := congrArg (List.take stop) eq'
    rw [List.take_left' (by simp [stop]),List.append_assoc (front ++ l),List.take_left' n.symm] at h
    exact h
  have suffix : xs.drop (stop+12) = little 4 l.length ++ last := by
    rw [same,List.append_assoc (front ++ l)] at eq'
    exact List.append_cancel_left eq'
  refine ⟨first,(xs.drop stop).take 12,last,nf,by simp [stop];omega,nl,?_⟩
  rw [← eq,← same,List.append_assoc (xs.take stop ++ _),← suffix,← List.drop_drop]
  rw [List.append_assoc,List.take_append_drop,List.take_append_drop]
#print axioms regionsExact
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

def pairs : Nat → Bytes → Bytes → Option Index
  | 0,a,b => if a.isEmpty && b.isEmpty then some [] else none
  | k+1,a,b => do
    let (size,x) ← word 8 a
    let (sum,y) ← word 8 b
    return (size,sum)::(← pairs k x y)

theorem columns (k : Nat) {a b : Bytes} {idx : Index} (ok : pairs k a b = some idx) :
    idx.length = k ∧ a = idx.flatMap (fun e => little 8 e.1) ∧
      b = idx.flatMap (fun e => little 8 e.2) := by
  induction k generalizing a b idx with
  | zero =>
    cases a <;> cases b <;> simp [pairs] at ok
    simp [ok]
  | succ k ih =>
    simp only [pairs,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨⟨n,x⟩,hx,⟨s,y⟩,hy,tail,h,e⟩ := ok
    simp at e
    subst idx
    dsimp only at h
    obtain ⟨len,l,r⟩ := ih h
    simp [(invert 8 hx).1,(invert 8 hy).1,len,l,r]

def symbol : Bytes → Option Bytes
  | 3::runtime::xs => do
    guard (runtime ≤ 16)
    return (← word (if runtime = 9 then 8 else if runtime = 10 then 1 else 0) xs).2
  | 4::marker::xs => if marker ≤ 6 then some xs else none
  | k::xs => do
    guard (k ≤ 8 ∧ k ≠ 3 ∧ k ≠ 4)
    return (← word 8 xs).2
  | _ => none

def declaration (xs : Bytes) : Option Bytes := do
  let rest ← symbol xs
  let (_,tail) ← field readLength rest
  return (← field (word 4) tail).2

def table (xs : Bytes) : Option Index := do
  let rest ← BodyFile.skipList declaration xs
  let (sizes,t) ← field (word 4) rest
  let (sums,endBytes) ← field (word 4) t
  guard (endBytes.length = 8)
  pairs (sizes.length/8) sizes sums

#print axioms columns
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

def seed : Nat := 0x8f3ad52c69e41b7d

def mix (state value : Nat) : Nat :=
  let v := state ^^^ ((value*0xd6b14c937e25a8f7)%2^64)
  (((v <<< 29) ||| (v >>> 35))*seed)%2^64

def lane (xs : Bytes) : Nat := xs.foldr (fun b acc => b + 256*acc) 0

def rounds : Nat → Bytes → Nat → Nat → Nat → Nat → List Nat
  | 0,_,a,b,c,d => [a,b,c,d]
  | n+1,xs,a,b,c,d =>
    rounds n (xs.drop 32) (mix a (lane (xs.take 8))) (mix b (lane ((xs.drop 8).take 8)))
      (mix c (lane ((xs.drop 16).take 8))) (mix d (lane ((xs.drop 24).take 8)))

-- The last round has implicit zero padding, even at a multiple of 32.
def checksum (xs : Bytes) : Nat :=
  (rounds (xs.length/32+1) xs seed seed seed seed).foldl mix xs.length

def valid (xs : Bytes) : Bool :=
  8 ≤ xs.length && xs.drop (xs.length-8) == little 8 (checksum (xs.take (xs.length-8)))

def read (xs : Bytes) : Option (List Bytes) := do
  let (groups,index,_) ← regions xs
  guard (valid index)
  let idx ← table index
  blocks checksum idx groups

theorem partition {xs : Bytes} {out : List Bytes} (ok : read xs = some out) :
    ∃ index tail : Bytes, ∃ idx : Index,
      xs = out.flatten ++ index ++ little 4 index.length ++ tail ∧
      valid index ∧ table index = some idx ∧ out.map List.length = idx.map Prod.fst ∧
      ∀ b ∈ out, 9 ≤ b.length ∧ b.drop (b.length-8) = little 8 (checksum (b.take (b.length-8))) := by
  simp only [read,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨groups,index,listing⟩,h,_,v,idx,hi,hb⟩ := ok
  obtain ⟨first,middle,last,_,_,_,eq⟩ := regionsExact h
  obtain ⟨flat,len,each⟩ := coverage hb
  refine ⟨index,first ++ listing ++ middle ++ little 4 listing.length ++ last,idx,
    ?_,by simpa [guard] using v,hi,len,each⟩
  dsimp only at flat
  simp only [eq,flat,List.append_assoc]

#print axioms partition
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

def payload (compiler xs : Bytes) : Option Bytes := do
  guard (!compiler.isEmpty && compiler.all fun x => x != 10 && x != 32 && x < 256)
  let prefixBytes := [114,97,116,116,108,101,32] ++ compiler ++ [32,111,98,106,101,99,116,10]
  guard (xs.take prefixBytes.length = prefixBytes)
  let (versions,a) ← field (word 8) (xs.drop prefixBytes.length)
  guard (10 ≤ versions.length && valid versions)
  let _ ← VersionBlock.parse (versions.take (versions.length-8))
  guard (valid (a.take 12))
  let (_,rest) ← word 12 a
  return rest

theorem suffix {compiler xs data : Bytes} (ok : payload compiler xs = some data) :
    ∃ start, xs = start ++ data := by
  simp only [payload,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨_,_,_,_,⟨vs,tail⟩,versions,_,_,_,_,_,_,⟨limits,rest⟩,depth,h⟩ := ok
  simp at h
  subst data
  dsimp only at depth
  have eq := sized (emit:=little 8) (fun h => (invert 8 h).1) versions
  let len := ([114,97,116,116,108,101,32] ++ compiler ++ [32,111,98,106,101,99,116,10]).length
  have cover := List.take_append_drop len xs
  change xs.drop len = _ at eq
  rw [eq,(invert 12 depth).1] at cover
  exact ⟨xs.take len ++ (little 8 vs.length ++ vs) ++ little 12 limits,
    by simpa only [List.append_assoc] using cover.symm⟩

#print axioms suffix
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

def advance (k : Nat) (xs : Bytes) : Option Bytes :=
  if k ≤ xs.length then some (xs.drop k) else none

def fixup (size : Nat) (xs : Bytes) : Option Bytes := do
  let (offset,a) ← word 4 xs
  let field::b := a | none
  guard (field ≤ 13 ∧ offset+(if field = 5 ∨ field = 7 then 7 else 4) ≤ size)
  let extra := if field ∈ [5,10,11] then 1 else if field ∈ [6,7,12,13] then 4 else 0
  symbol (← advance extra b)

def run (xs : Bytes) : Option Bytes := do
  let (n,tail) ← word 8 xs
  advance (n+8) tail

def pointer (xs : Bytes) : Option Bytes := do
  advance 8 (← symbol (← advance 8 xs))

def definition (xs : Bytes) : Option Bytes := do
  let tag::tail ← declaration xs | none
  if tag = 0 then
    let (code,a) ← field (word 4) tail
    BodyFile.skipList (fixup code.length) a
  else if tag = 1 ∨ tag = 2 then
    let a ← BodyFile.skipList run tail
    advance 8 (← BodyFile.skipList pointer a)
  else
    guard (tag ≤ 5)
    advance 16 tail

def members : Nat → Bytes → Option (List Bytes)
  | 0,xs => if xs.isEmpty then some [] else none
  | k+1,xs => do
    let tail ← definition xs
    let n := xs.length-tail.length
    guard (0 < n ∧ xs.drop n = tail)
    return xs.take n :: (← members k tail)

theorem complete (k : Nat) {xs : Bytes} {rs : List Bytes} (ok : members k xs = some rs) :
    rs.length = k ∧ rs.flatten = xs := by
  induction k generalizing xs rs with
  | zero =>
    cases xs <;> simp [members] at ok
    simp [ok]
  | succ k ih =>
    simp only [members,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨tail,_,_,valid,rest,h,e⟩ := ok
    simp [guard] at valid e
    subst rs
    obtain ⟨len,eq⟩ := ih h
    simp only [List.length_cons,len,List.flatten_cons,eq,true_and]
    exact (congrArg (fun t => xs.take (xs.length-tail.length) ++ t) valid.2.symm).trans (List.take_append_drop _ _)

def group (block : Bytes) : Option (List Bytes) := do
  let count::tail := block | none
  guard (0 < count ∧ count ≤ 9 ∧ 8 ≤ tail.length)
  members count (tail.take (tail.length-8))

def named (name xs : Bytes) : Bool :=
  match functionBody xs with
  | some (_,label,_,_,_) => label == name
  | _ => false

def select (compiler file name : Bytes) : Option Bytes := do
  let groups ← read (← payload compiler file)
  let rows ← groups.mapM group
  let [caller] := rows.flatten.filter (named name) | none
  return caller

#print axioms complete
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

theorem member {groups : List Bytes} {rows : List (List Bytes)} {rs : List Bytes}
    (ok : groups.mapM group = some rows) (hit : rs ∈ rows) :
    ∃ b ∈ groups, group b = some rs := by
  induction groups generalizing rows with
  | nil => simp at ok; subst rows; contradiction
  | cons x xs ih =>
    simp only [List.mapM_cons,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨r,h,tail,ht,e⟩ := ok
    simp at e
    subst rows
    rcases List.mem_cons.mp hit with rfl | next
    · exact ⟨x,by simp,h⟩
    · obtain ⟨b,m,eq⟩ := ih ht next
      exact ⟨b,List.mem_cons_of_mem _ m,eq⟩

theorem inside {b : Bytes} {rs : List Bytes} {caller : Bytes}
    (ok : group b = some rs) (hit : caller ∈ rs) :
    ∃ left right, b = left ++ caller ++ right := by
  cases b with
  | nil => contradiction
  | cons n tail =>
    simp only [group,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨_,_,h⟩ := ok
    obtain ⟨_,eq⟩ := complete n h
    obtain ⟨pre,post,parts⟩ := List.append_of_mem hit
    refine ⟨n::pre.flatten,post.flatten ++ tail.drop (tail.length-8),?_⟩
    have cover := List.take_append_drop (tail.length-8) tail
    rw [← eq,parts] at cover
    simpa [List.append_assoc] using congrArg (List.cons n) cover.symm

#print axioms member
#print axioms inside
end ObjectIndex

namespace ObjectIndex
open Package VersionBlock ObjectFile

theorem located {compiler file name caller : Bytes} (ok : select compiler file name = some caller) :
    ∃ (s : BodySymbol.Slice) (block : Bytes), s.offset+s.size ≤ file.length ∧
      BodySymbol.content s file = caller ∧ named name caller ∧
      block.drop (block.length-8) = little 8 (checksum (block.take (block.length-8))) ∧
      ∃ rs, group block = some rs ∧ caller ∈ rs := by
  simp only [select,bind,Option.bind_eq_some_iff] at ok
  obtain ⟨xs,h,groups,r,rows,hr,e⟩ := ok
  split at e
  · rename_i chosen filtered
    simp at e
    subst caller
    have hit : chosen ∈ rows.flatten.filter (named name) := by rw [filtered]; simp
    obtain ⟨mem,matchName⟩ := List.mem_filter.mp hit
    obtain ⟨rs,rsIn,chosenIn⟩ := List.mem_flatten.mp mem
    obtain ⟨block,blockIn,groupEq⟩ := member hr rsIn
    obtain ⟨a,b,shape⟩ := inside groupEq chosenIn
    obtain ⟨before,front⟩ := suffix h
    obtain ⟨index,tail,idx,eq,_,_,_,valid⟩ := partition r
    obtain ⟨_,sum⟩ := valid block blockIn
    obtain ⟨left,right,parts⟩ := List.append_of_mem blockIn
    let pre := before ++ left.flatten ++ a
    let post := b ++ right.flatten ++ index ++ little 4 index.length ++ tail
    have spanEq : file = pre ++ chosen ++ post := by
      simp only [pre,post,front,eq,parts,List.flatten_append,List.flatten_cons,shape,List.append_assoc]
    refine ⟨⟨pre.length,chosen.length⟩,block,?_,?_,matchName,sum,rs,groupEq,chosenIn⟩
    · simp [spanEq]
    · simp [BodySymbol.content,spanEq,List.append_assoc]
  · contradiction

#print axioms located
end ObjectIndex

namespace ObjectIndex
open Package Replay Boundary Flags Calls

def label := "wordmath::product".toUTF8.data.toList.map UInt8.toNat

theorem product {record : Record} {root runtime compiler : Bytes} {files : List (Bytes × Bytes)}
    {bodies object : Pass} {link : Bytes → Bytes} {start limit : Nat} {loads : List Segments.Load}
    {caller : Bytes} {helper : Bytes} {reference : Nat} {before : List Int}
    (cold : matchesBuild record root files bodies object link)
    (elf : Elf.inspect record.elf = some (start,loads,limit))
    (pack : accepts runtime record.wasm (record.elf.take limit))
    (paths : ∀ p ∈ [difference,Calls.product,left,right],
      LoadedCalls.check loads p (LoadedCalls.snapshot record.elf p))
    (chosen : select compiler record.object label = some caller)
    (witness : BodyFile.check compiler record.bodies caller helper
      (Package.base+512240 : Nat) (Package.base+192672 : Nat) reference before
      ((Linked.slice (fileWord record.elf) 512240 6).map Int.ofNat))
    (env : Nat → W → W → W) (contract : ∀ a b, env reference a b = a*b) :
    ∃ r ram, select compiler (object root files) label = some caller ∧
      BodyFile.resolve compiler (bodies root files) caller =
        some r ∧ init runtime record.wasm (fun _ => 0) = some ram ∧
      ∀ (fallback : Nat → Nat) (a b fp ret : W) (cells : Cells) (q : W),
        executable ret → outside q →
        ∃ value, BodySymbol.evaluate env (BodyFile.encode r) reference a b = some value ∧
          call (readPath (fun i => (Elf.grown ram loads i).getD (fallback i)) Calls.product)
            512160 a b fp ret cells q = some (value,ret,stack+8,fp,ret,cells q) := by
  obtain ⟨s,_,_,eq,_⟩ := located chosen
  rw [← eq] at witness
  obtain ⟨r,ram,found,loaded,run⟩ := BodyFile.product cold elf pack paths witness env contract
  rw [← cold.2.2.2.1,eq] at found
  rw [← cold.2.2.2.1]
  exact ⟨r,ram,chosen,found,loaded,run⟩

#print axioms product
end ObjectIndex
