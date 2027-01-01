-- SPDX-License-Identifier: Apache-2.0
-- TraceModule.lean locates these fragments in a complete accepted image.
-- Model the predicate and the exit from the enclosing loop and block.
namespace BranchBytes
open ContextExit

def test (w : Nat) : List Nat :=
  if w/2^24 = 0x54 then Conditions.code[w%16]?.getD []
  else Compare.bytes (2*(w/2^31)+w/2^24%2) (w%32)

def suffix (invert : Bool) (alt : Int) (charge : Nat) : List Int :=
  (if invert then [69] else []) ++ [4,64,66] ++ Branches.encode 5 alt ++
    [33,37,32,0,66] ++ Branches.encode 2 charge ++ [125,33,0,12,2,11]

def jump (pc : Int) (w : Nat) := pc + Branches.displacement (w/32 : Nat) 19

def code (pc observed : Int) (w j : Nat) : List Int :=
  if jump pc w = pc+4 then []
  else (test w).map Int.ofNat ++ suffix (decide (observed = jump pc w))
    (if observed = jump pc w then pc+4 else jump pc w) (j+1)

def check (pc observed : Int) (w j : Nat) (fragment : List Int) : Bool :=
  decide (0x400000 ≤ pc ∧ pc < 2^32 ∧ observed < 2^32 ∧ w < 2^32 ∧ j < 512 ∧
    (w/2^24 = 0x54 ∨ w/2^25%64 = 26) ∧
    (observed = jump pc w ∨ observed = pc+4) ∧ fragment = code pc observed w j)

-- Both typed predicate evaluators preserve an arbitrary stack below
-- their result. The caller supplies the decoded instruction class.
def Predicate (s : Context) (w : Nat) (cs : List Nat) (v : Bool) : Prop :=
  if w/2^24 = 0x54 then
    ∀ stack, Conditions.run s.nzcv.val cs stack = some (.bit v :: stack)
  else
    ∀ stack, Compare.run s.regs cs stack = some (Compare.flag v :: stack)

theorem predicate (s : Context) (w : Nat) : Predicate s w (test w) (taken s w) := by
  unfold Predicate test taken
  by_cases tag : w/2^24 = 0x54
  · simp only [tag,ite_true]
    intro stack
    have h := Conditions.predicate ⟨w%16,by omega⟩ s.nzcv stack
    cases hx : Conditions.code[w%16]? with
    | none => simp [hx] at h
    | some cs => simpa [hx] using h
  · simp only [tag,ite_false]
    exact Compare.execute _ _ (by omega) _

-- Decode both immediates from the instruction stream. The literals
-- have to be followed by the right local assignments and br depth.
def readExit (cs : List Int) : Option (Int × Int) := do
  let (alt,rest) ← Branches.read cs
  let 33::37::32::0::66::tail := rest | none
  let (charge,last) ← Branches.read tail
  guard (last = [125,33,0,12,2,11])
  return (alt,charge)

def execute (observed : Int) (value : Bool) (cs : List Int) : Option (Int × Int) :=
  match cs with
  | 69::4::64::66::rest => if value then some (observed,0) else readExit rest
  | 4::64::66::rest => if value then readExit rest else some (observed,0)
  | _ => none

theorem readback (alt : Int) (j : Nat) (lo : 0 ≤ alt) (hi : alt < 2^33)
    (bound : j < 512) :
    readExit (Branches.encode 5 alt ++ [33,37,32,0,66] ++
      Branches.encode 2 (j+1 : Nat) ++ [125,33,0,12,2,11]) = some (alt,Int.ofNat (j+1)) := by
  have a := Branches.roundtrip 4 alt (fits:=by omega)
  have b := Branches.roundtrip 1 ((j : Int)+1) (fits:=by omega)
  simp only [List.append_assoc,readExit,a]
  simp [b,guard]

theorem suffixRun (predicted alt : Int) (inv value : Bool) (j : Nat)
    (lo : 0 ≤ alt) (hi : alt < 2^33) (bound : j < 512) :
    execute predicted value (suffix inv alt (j+1)) =
      if value = inv then some (predicted,0) else some (alt,Int.ofNat (j+1)) := by
  have h := readback alt j lo hi bound
  simp only [List.append_assoc] at h
  cases inv <;> cases value <;>
    simp only [suffix,List.append_assoc, Bool.false_eq_true,ite_false,ite_true,
      List.nil_append,List.cons_append,execute] <;> simp_all

-- The outcome gives the next guest PC and the amount charged now.
-- A continuation defers its charge until the next exit or backedge.
inductive Runs (s : Context) (w : Nat) (observed : Int) : List Int → Int → Int → Prop where
  | skip : Runs s w observed [] observed 0
  | branch {cs rest value dest charge}
      (eval : Predicate s w cs value) (out : execute observed value rest = some (dest,charge)) :
      Runs s w observed (cs.map Int.ofNat ++ rest) dest charge

theorem sound {pc observed : Int} {w j : Nat} {fragment : List Int}
    (ok : check pc observed w j fragment) (s : Context) :
    let actual := if taken s w then jump pc w else pc+4
    Runs s w observed fragment actual (if observed = actual then 0 else (↑(j+1 : Nat))) := by
  obtain ⟨lo,hi,_,_,bound,_,edge,rfl⟩ := of_decide_eq_true ok
  have range : 0 ≤ jump pc w ∧ jump pc w < 2^33 := by
    simp [jump,Branches.displacement]
    split <;> omega
  by_cases same : jump pc w = pc+4
  · have eq : observed = pc+4 := by omega
    simp only [code,same,ite_true,ite_self,← eq]
    exact .skip
  · rw [code,ite_eq_right same]
    apply Runs.branch (predicate s w)
    rw [suffixRun observed (if observed = jump pc w then pc+4 else jump pc w) _ _ j (by split <;> omega) (by split <;> omega) bound]
    rcases edge with rfl | rfl <;> cases taken s w <;> simp [same,Ne.symm same]

#print axioms predicate
#print axioms readback
#print axioms suffixRun
#print axioms sound
end BranchBytes

namespace BranchBytes
open ContextExit

theorem transfer {pc observed : Int} {w j n : Nat} {fragment : List Int}
    (ok : check pc observed w j fragment) (s : Context)
    (fuel : BitVec 64) (index : j < n) (enough : n ≤ fuel.toNat) :
    let actual := if taken s w then jump pc w else pc+4
    let charge := if observed = actual then 0 else j+1
    Runs s w observed fragment actual charge ∧
    Branches.trace pc (pc + Branches.sx (w/32 : Nat) 19 * 4) observed (taken s w) j =
      some ⟨actual,charge⟩ ∧
    (fuel - BitVec.ofNat 64 charge).toNat + charge = fuel.toNat := by
  obtain ⟨lo,hi,_,_,_,_,edge,_⟩ := of_decide_eq_true ok
  have result := sound ok s
  have range : 0 ≤ jump pc w ∧ jump pc w < 2^33 := by
    simp [jump,Branches.displacement]
    split <;> omega
  rw [Branches.signed _ 19 (by decide)]
  change _ ∧ Branches.trace pc (jump pc w) observed _ j = _ ∧ _
  rw [Branches.transfer _ _ _ _ _ edge (by omega) (by omega)]
  dsimp only at result ⊢
  let actual := if taken s w then jump pc w else pc+4
  have small : actual % 2^64 = actual := Int.emod_eq_of_lt
    (by unfold actual; split <;> omega) (by unfold actual; split <;> omega)
  rw [small]
  by_cases same : observed = actual
  · simp only [actual] at same
    simp [same] at result ⊢
    exact ⟨result,rfl⟩
  · simp only [actual] at same
    simp only [ite_eq_right same] at result ⊢
    exact ⟨result,rfl,Trace.exact_sub n fuel (.branch j) (by omega) index enough⟩

-- Addresses are absolute offsets into the final module. The generator
-- supplies instruction boundaries, which can coincide for elided tests.
structure Site where
  pc : Int
  observed : Int
  word : Nat
  index : Nat
  first : Nat
  last : Nat

def slice (image : List Int) (site : Site) :=
  (image.drop site.first).take (site.last-site.first)

def valid (image : List Int) (site : Site) : Bool :=
  decide (site.first ≤ site.last ∧ site.last ≤ image.length) &&
    check site.pc site.observed site.word site.index (slice image site)

theorem covered {image : List Int} {sites : List Site} (ok : sites.all (valid image))
    {site : Site} (member : site ∈ sites) (s : Context) :
    let actual := if taken s site.word then jump site.pc site.word else site.pc+4
    image = image.take site.first ++ slice image site ++ image.drop site.last ∧
    Runs s site.word site.observed (slice image site) actual
      (if site.observed = actual then 0 else ↑(site.index+1 : Nat)) := by
  obtain ⟨bounds,h⟩ := Bool.and_eq_true_iff.mp (List.all_eq_true.mp ok site member)
  obtain ⟨lo,_⟩ := of_decide_eq_true bounds
  refine ⟨?_,sound h s⟩
  have tail : image.drop site.last = (image.drop site.first).drop (site.last-site.first) := by
    rw [List.drop_drop,Nat.add_sub_of_le lo]
  rw [slice,List.append_assoc,tail,List.take_append_drop,List.take_append_drop]

#print axioms transfer
#print axioms covered
end BranchBytes

namespace BranchBytes

def readLink (lr : Int) : List Int → Option Int
  | [] => some lr
  | 66 :: cs => do
    let (value,tail) ← Branches.read cs
    guard (tail = [33,31])
    return value
  | _ => none

def direct (pc observed : Int) (w : Nat) (fragment : List Int) : Bool :=
  decide (0 ≤ pc ∧ pc < 2^32 ∧ 0 ≤ observed ∧ observed < 2^32 ∧
    w < 2^32 ∧ w / 2^26 % 32 = 5 ∧ observed = pc + Branches.displacement w 26 ∧
    fragment = if w ≥ 2^31 then [66] ++ Branches.encode 5 (pc+4) ++ [33,31] else [])

theorem link {pc observed : Int} {w : Nat} {fragment : List Int}
    (ok : direct pc observed w fragment) (lr : Int) :
    ∃ saved, readLink lr fragment = some saved ∧
      Branches.direct pc w observed lr (decide (w ≥ 2^31)) = some (observed,saved) ∧
      saved = if w ≥ 2^31 then Branches.address pc 4 else lr := by
  obtain ⟨lo,hi,_,_,_,_,dest,bytes⟩ := of_decide_eq_true ok
  have small : Branches.address pc 4 = pc+4 := Int.emod_eq_of_lt (by omega) (by omega)
  have decode := Branches.roundtrip 4 (pc+4) [33,31] (by omega)
  rw [bytes,Branches.direct,Branches.signed _ 26 (by decide),ite_eq_left dest,small]
  by_cases call : w ≥ 2^31
  · exact ⟨pc+4,by simp [call,readLink,decode,guard],by simp [call],by simp [call]⟩
  · exact ⟨lr,by simp [call,readLink],by simp [call],by simp [call]⟩

#print axioms link
end BranchBytes

namespace BranchBytes

-- Decode the unsigned entry test and the charge before br 0.
def guardBytes (n : Nat) := [2,64,3,64,32,0,66] ++ Branches.encode 2 n ++ [84,13,1]
def lapBytes (n : Nat) := [32,0,66] ++ Branches.encode 2 n ++ [125,33,0,12,0,11,11]

def readGuard (fuel : BitVec 64) : List Int → Option Bool
  | 2::64::3::64::32::0::66::cs => do
    let (k,tail) ← Branches.read cs
    guard (tail = [84,13,1])
    return decide (fuel.toNat < k.toNat)
  | _ => none

def readLap (fuel : BitVec 64) : List Int → Option (BitVec 64)
  | 32::0::66::cs => do
    let (k,tail) ← Branches.read cs
    guard (tail = [125,33,0,12,0,11,11])
    return fuel - BitVec.ofNat 64 k.toNat
  | _ => none

theorem guardAndLap {n : Nat} (pos : 0 < n) (cap : n ≤ 512) (fuel : BitVec 64) :
    readGuard fuel (guardBytes n) = some (decide (fuel.toNat < n)) ∧
    (readGuard fuel (guardBytes n) = some false →
      ∃ left, readLap fuel (lapBytes n) = some left ∧ left.toNat+n = fuel.toNat) := by
  have k := Branches.roundtrip 1 n (fits:=by omega)
  have enter : readGuard fuel (guardBytes n) = some (decide (fuel.toNat < n)) := by
    simp [readGuard,guardBytes,k,guard]
  refine ⟨enter,?_⟩
  intro enough
  rw [enter] at enough
  simp at enough
  refine ⟨_,?_,Trace.exact_sub n fuel .backedge pos trivial enough⟩
  simp [Trace.cost,readLap,lapBytes,k,guard]

#print axioms guardAndLap
end BranchBytes
