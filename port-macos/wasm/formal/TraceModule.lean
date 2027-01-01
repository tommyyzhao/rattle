-- SPDX-License-Identifier: Apache-2.0
namespace TraceModule
open Package BranchBytes ContextExit

def header : Bytes := [0,97,115,109,1,0,0,0,1,6,1,96,1,126,1,126,
  2,8,1,1,101,1,109,2,0,0,3,2,1,0,7,5,1,1,102,0,0,10]

def frame (xs : Bytes) := emit 5 xs.length ++ xs

def unframe (xs : Bytes) : Option Bytes := do
  let (n,rest) ← Replay.size 5 xs
  if n = rest.length ∧ n < 2^32 then some rest else none

theorem exactFrame {xs rest : Bytes} (ok : unframe xs = some rest) :
    xs = frame rest ∧ rest.length < 2^32 := by
  cases h : Replay.size 5 xs with
  | none => simp [unframe,h] at ok
  | some pair =>
    obtain ⟨n,tail⟩ := pair
    simp [unframe,h] at ok
    obtain ⟨⟨rfl,bound⟩,rfl⟩ := ok
    exact ⟨Replay.minimal h,bound⟩

def strip (pattern xs : Bytes) : Option Bytes :=
  if xs.take pattern.length = pattern then some (xs.drop pattern.length) else none

theorem splitBytes {pattern xs rest : Bytes} (ok : strip pattern xs = some rest) :
    xs = pattern ++ rest := by
  simp [strip] at ok
  exact (List.take_append_drop pattern.length xs).symm.trans
    (by rw [ok.1,ok.2])

def walk : List Bytes → Bytes → Option Bytes
  | [],xs => some xs
  | c::cs,xs => (strip c xs).bind (walk cs)

theorem segments {cs : List Bytes} {xs rest : Bytes} (ok : walk cs xs = some rest) :
    xs = cs.flatten ++ rest := by
  induction cs generalizing xs with
  | nil => simpa [walk] using ok
  | cons c cs ih =>
    obtain ⟨tail,h,k⟩ := Option.bind_eq_some_iff.mp ok
    rw [splitBytes h,ih k,List.flatten_cons,List.append_assoc]

def moduleBody (image : Bytes) : Option Bytes := do
  let code ← strip header image
  let sectionData ← unframe code
  let body ← strip [1] sectionData
  let locals ← unframe body
  strip [1,37,126] locals

def envelope (body : Bytes) := header ++ frame (1 :: frame ([1,37,126] ++ body))

theorem canonical {image body : Bytes} (ok : moduleBody image = some body) :
    image = envelope body := by
  unfold moduleBody at ok
  obtain ⟨code,h,k⟩ := Option.bind_eq_some_iff.mp ok
  obtain ⟨data,a,k⟩ := Option.bind_eq_some_iff.mp k
  obtain ⟨fn,b,k⟩ := Option.bind_eq_some_iff.mp k
  obtain ⟨locals,c,d⟩ := Option.bind_eq_some_iff.mp k
  rw [splitBytes h,(exactFrame a).1,splitBytes b,(exactFrame c).1,splitBytes d]
  rfl

def validate (image pre : Bytes) (cs : List Bytes) (post : Bytes) : Bool :=
  decide ((moduleBody image).bind (walk (pre::cs)) = some post)

theorem layout {image pre post : Bytes} {cs : List Bytes}
    (ok : validate image pre cs post) :
    image = envelope (pre ++ cs.flatten ++ post) := by
  obtain ⟨body,h,k⟩ := Option.bind_eq_some_iff.mp (of_decide_eq_true ok)
  rw [canonical h,segments k,List.flatten_cons]

def atSite (image pre : Bytes) (before : List Bytes) (len : Nat) : Bytes :=
  (((moduleBody image).getD []).drop (pre ++ before.flatten).length).take len

theorem located {image pre post chunk : Bytes} {before after : List Bytes}
    (ok : validate image pre (before ++ chunk::after) post) :
    atSite image pre before chunk.length = chunk := by
  obtain ⟨body,h,k⟩ := Option.bind_eq_some_iff.mp (of_decide_eq_true ok)
  have eq : body = (pre ++ before.flatten) ++ (chunk ++ (after.flatten ++ post)) := by
    rw [segments k]
    simp [List.append_assoc]
  simp only [atSite,h,Option.getD_some,eq,List.drop_left,List.take_left]

theorem branch {image pre post chunk : Bytes} {before after : List Bytes}
    {pc observed : Int} {w : Nat}
    (ok : validate image pre (before ++ chunk::after) post)
    (validSite : check pc observed w before.length (chunk.map Int.ofNat)) (s : Context) :
    let actual := if taken s w then jump pc w else pc+4
    Runs s w observed ((atSite image pre before chunk.length).map Int.ofNat)
      actual (if observed = actual then 0 else (↑(before.length+1 : Nat))) := by
  rw [located ok]
  exact sound validSite s

#print axioms exactFrame
#print axioms segments
#print axioms canonical
#print axioms layout
#print axioms located
#print axioms branch
end TraceModule
