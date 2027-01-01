-- SPDX-License-Identifier: Apache-2.0
-- The two lists inside a Rattle stage version block. Checksum and
-- outer envelope validation take place before this parser is entered.
namespace VersionBlock
open Package Replay

def little : Nat → Nat → Bytes
  | 0, _ => []
  | k+1, n => n%256 :: little k (n/256)

def word : Nat → Bytes → Option (Nat × Bytes)
  | 0, xs => some (0,xs)
  | _+1, [] => none
  | k+1, x::xs => do
    guard (x < 256)
    let (high,rest) ← word k xs
    return (x + 256*high, rest)

theorem invert (k : Nat) {xs rest : Bytes} {n : Nat}
    (ok : word k xs = some (n,rest)) : xs = little k n ++ rest ∧ n < 256^k := by
  induction k generalizing xs n with
  | zero => simp [word] at ok; simp [little, ok.1.symm, ok.2]
  | succ k ih =>
    cases xs with
    | nil => simp [word] at ok
    | cons x xs =>
      by_cases valid : x < 256
      · cases h : word k xs with
        | none => simp [word, valid, h] at ok
        | some p =>
          obtain ⟨high, tail⟩ := p
          simp [word, valid, h] at ok
          obtain ⟨rfl,rfl⟩ := ok
          obtain ⟨eq,limit⟩ := ih h
          rw [little, show (x+256*high)%256=x by omega,
              show (x+256*high)/256=high by omega, Nat.pow_succ, eq]
          exact ⟨rfl,by omega⟩
      · simp [word,valid,guard] at ok; cases ok

def lengthBytes (n : Nat) : Bytes := if n < 255 then [n] else 255 :: little 4 n

def readLength : Bytes → Option (Nat × Bytes)
  | [] => none
  | x::xs =>
    if x < 255 then some (x,xs)
    else if x = 255 then do
      let (n,rest) ← word 4 xs
      guard (255 ≤ n)
      return (n,rest)
    else none

theorem canonicalLength {xs rest : Bytes} {n : Nat}
    (ok : readLength xs = some (n,rest)) : xs = lengthBytes n ++ rest ∧ n < 2^32 := by
  cases xs with
  | nil => simp [readLength] at ok
  | cons x xs =>
    by_cases short : x < 255
    · simp [readLength,short] at ok
      obtain ⟨rfl,rfl⟩ := ok
      exact ⟨by simp [lengthBytes, short], by omega⟩
    by_cases tag : x = 255
    · subst x
      cases h : word 4 xs with
      | none => simp [readLength,h] at ok
      | some p =>
        obtain ⟨m,tail⟩ := p
        by_cases long : 255 ≤ m
        · simp [readLength,h,long,guard] at ok
          obtain ⟨rfl,rfl⟩ := ok
          obtain ⟨eq,bound⟩ := invert 4 h
          exact ⟨by simp [lengthBytes, Nat.not_lt.mpr long,eq],by omega⟩
        · simp [readLength,h,long,guard] at ok; cases ok
    · simp [readLength,short,tag] at ok

#print axioms invert
#print axioms canonicalLength
end VersionBlock

namespace VersionBlock
open Package Replay

def entry (v : Version) := lengthBytes v.1.length ++ v.1 ++ little 8 v.2

def parseOne (xs : Bytes) : Option (Version × Bytes) := do
  let (n,tail) ← readLength xs
  if n > tail.length then none else
    let (version,rest) ← word 8 (tail.drop n)
    return ((tail.take n, version), rest)

theorem one {xs rest : Bytes} {v : Version}
    (ok : parseOne xs = some (v,rest)) : xs = entry v ++ rest := by
  cases hl : readLength xs with
  | none => simp [parseOne,hl] at ok
  | some p =>
    obtain ⟨n,tail⟩ := p
    by_cases h : n > tail.length
    · simp [parseOne,hl,h] at ok
    cases hw : word 8 (tail.drop n) with
    | none => simp [parseOne,hl,h,hw] at ok
    | some q =>
      obtain ⟨a,ts⟩ := q
      simp [parseOne,hl,h,hw] at ok
      obtain ⟨rfl,rfl⟩ := ok
      have len : (tail.take n).length = n := by simp; omega
      rw [(canonicalLength hl).1]
      simp only [entry, len, List.append_assoc, ← (invert 8 hw).1, List.take_append_drop]

def parseRows : Nat → Bytes → Option (List Version × Bytes)
  | 0, xs => some ([],xs)
  | k+1, xs => do
    let (v,tail) ← parseOne xs
    let (vs,rest) ← parseRows k tail
    return (v::vs,rest)

theorem rows (k : Nat) {xs rest : Bytes} {vs : List Version}
    (ok : parseRows k xs = some (vs,rest)) :
    xs = vs.flatMap entry ++ rest ∧ vs.length = k := by
  induction k generalizing xs vs with
  | zero => simp [parseRows] at ok; obtain ⟨rfl,rfl⟩ := ok; simp
  | succ k ih =>
    cases h : parseOne xs with
    | none => simp [parseRows,h] at ok
    | some p =>
      obtain ⟨v,tail⟩ := p
      cases h' : parseRows k tail with
      | none => simp [parseRows,h,h'] at ok
      | some q =>
        obtain ⟨us,ts⟩ := q
        simp [parseRows,h,h'] at ok
        obtain ⟨rfl,rfl⟩ := ok
        obtain ⟨eq,len⟩ := ih h'
        simp [one h, eq, len]

def group (vs : List Version) := lengthBytes vs.length ++ vs.flatMap entry

def parseList (xs : Bytes) : Option (List Version × Bytes) := do
  let (n,tail) ← readLength xs
  parseRows n tail

theorem groupBytes {xs rest : Bytes} {vs : List Version}
    (ok : parseList xs = some (vs,rest)) : xs = group vs ++ rest := by
  cases h : readLength xs with
  | none => simp [parseList,h] at ok
  | some p =>
    obtain ⟨n,tail⟩ := p
    simp [parseList,h] at ok
    obtain ⟨eq,len⟩ := rows n ok
    simp [(canonicalLength h).1,eq,group,len]

#print axioms one
#print axioms rows
#print axioms groupBytes
end VersionBlock

namespace VersionBlock
open Package Replay

def parse (xs : Bytes) : Option (List Version × List Version) := do
  let (own,tail) ← parseList xs
  let (used,rest) ← parseList tail
  if rest.isEmpty then some (own,used) else none

theorem block {xs : Bytes} {own used : List Version}
    (ok : parse xs = some (own,used)) : xs = group own ++ group used := by
  cases h : parseList xs with
  | none => simp [parse,h] at ok
  | some p =>
    obtain ⟨o,tail⟩ := p
    cases h' : parseList tail with
    | none => simp [parse,h,h'] at ok
    | some q =>
      obtain ⟨u,rest⟩ := q
      cases rest with
      | cons => simp [parse,h,h'] at ok
      | nil =>
        simp [parse,h,h'] at ok
        obtain ⟨rfl,rfl⟩ := ok
        simp [groupBytes h, groupBytes h']

-- Only the first two records and both dependency lists must agree.
-- All and exported body IDs occur solely in the bodies file.
theorem linkedBytes {body object : Bytes} {b o : Header} {libs : List Header}
    (bp : parse body = some (b.own,b.used)) (op : parse object = some (o.own,o.used))
    (ok : linked b o libs) :
    ∃ all exported,
      body = group (o.own ++ [all,exported]) ++ group o.used ∧
      object = group o.own ++ group o.used ∧
      ∀ v ∈ b.used, ∃ l ∈ libs, l.compiler = o.compiler ∧ v ∈ l.own := by
  obtain ⟨⟨a,c,eq⟩,providers⟩ := interfaces ok
  exact ⟨a,c,by rw [block bp,eq,ok.2.2.2.2.1],block op,providers⟩

#print axioms block
#print axioms linkedBytes
end VersionBlock
