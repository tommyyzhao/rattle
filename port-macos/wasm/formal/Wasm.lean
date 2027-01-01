-- SPDX-License-Identifier: Apache-2.0
import Std

namespace Pilot
abbrev Word := BitVec 64
abbrev Bytes := List Nat

inductive Slot where
  | word (x : Word)
  | flag (x : Bool)
open Slot

-- Top of stack first. The decoder removes the final end instruction.
def run (a b : Word) : Bytes → List Slot → Option (List Slot)
  | [], s => some s
  | 32 :: 0 :: cs, s => run a b cs (word a :: s)
  | 32 :: 1 :: cs, s => run a b cs (word b :: s)
  | 124 :: cs, word y :: word x :: s => run a b cs (word (x + y) :: s)
  | 125 :: cs, word y :: word x :: s => run a b cs (word (x - y) :: s)
  | 126 :: cs, word y :: word x :: s => run a b cs (word (x * y) :: s)
  | 84 :: cs, word y :: word x :: s => run a b cs (flag (x.ult y) :: s)
  | 27 :: cs, flag c :: word y :: word x :: s => run a b cs (word (if c then x else y) :: s)
  | _, _ => none

inductive Expr where
  | first | second
  | plus (x y : Expr) | minus (x y : Expr) | times (x y : Expr)
  | choose (x y yes no : Expr)
open Expr

def value (a b : Word) : Expr → Word
  | first => a
  | second => b
  | plus x y => value a b x + value a b y
  | minus x y => value a b x - value a b y
  | times x y => value a b x * value a b y
  | choose x y l r => if (value a b x).ult (value a b y) then value a b l else value a b r

def lower : Expr → Bytes
  | first => [32,0]
  | second => [32,1]
  | plus x y => lower x ++ lower y ++ [124]
  | minus x y => lower x ++ lower y ++ [125]
  | times x y => lower x ++ lower y ++ [126]
  | choose x y l r => lower l ++ lower r ++ lower x ++ lower y ++ [84,27]

theorem lower_correct (a b : Word) (e : Expr) (cs : Bytes) (s : List Slot) :
    run a b (lower e ++ cs) s = run a b cs (word (value a b e) :: s) := by
  induction e generalizing cs s <;> simp [lower, value, List.append_assoc, *, run]

-- Exact canonical profile. All sizes, counts and indices fit one ULEB byte.
def names := ["difference", "product", "larger", "double_plus", "undo",
              "next_product", "minimum", "add_words"]

def sized (xs : Bytes) : Bytes := xs.length :: xs

def header : Bytes :=
  let exports := names.zipIdx.flatMap fun (n, i) => sized (n.toList.map Char.toNat) ++ [0,i]
  [0,97,115,109,1,0,0,0,1,7,1,96,2,126,126,1,126,3,9,8,0,0,0,0,0,0,0,0,7] ++
    sized (8 :: exports) ++ [10]

def readBodies : Nat → Bytes → Option (List Bytes)
  | 0, [] => some []
  | k+1, n :: 0 :: rest => do
    guard (2 ≤ n ∧ n < 128 ∧ n-1 ≤ rest.length)
    guard (rest[n-2]? = some 11)
    return rest.take (n-2) :: (← readBodies k (rest.drop (n-1)))
  | _, _ => none

def decode (bs : Bytes) : Option (List Bytes) := do
  guard (bs.take header.length = header)
  let size :: 8 :: rest := bs.drop header.length | none
  guard (size < 128 ∧ size = rest.length + 1)
  readBodies 8 rest

def invoke (bs : Bytes) (name : String) (a b : Word) : Option Word := do
  let bodies ← decode bs
  let code ← bodies[names.idxOf name]?
  let [word result] ← run a b code [] | none
  return result

-- The driver replaces only this literal with the complete candidate byte array.
def image : Bytes := [0, 97, 115, 109, 1, 0, 0, 0, 1, 7, 1, 96, 2, 126, 126, 1, 126, 3, 9, 8, 0, 0, 0, 0, 0, 0, 0, 0, 7, 91, 8, 10, 100, 105, 102, 102, 101, 114, 101, 110, 99, 101, 0, 0, 7, 112, 114, 111, 100, 117, 99, 116, 0, 1, 6, 108, 97, 114, 103, 101, 114, 0, 2, 11, 100, 111, 117, 98, 108, 101, 95, 112, 108, 117, 115, 0, 3, 4, 117, 110, 100, 111, 0, 4, 12, 110, 101, 120, 116, 95, 112, 114, 111, 100, 117, 99, 116, 0, 5, 7, 109, 105, 110, 105, 109, 117, 109, 0, 6, 9, 97, 100, 100, 95, 119, 111, 114, 100, 115, 0, 7, 10, 84, 8, 7, 0, 32, 0, 32, 1, 125, 11, 7, 0, 32, 0, 32, 1, 126, 11, 12, 0, 32, 1, 32, 0, 32, 0, 32, 1, 84, 27, 11, 10, 0, 32, 0, 32, 0, 124, 32, 1, 124, 11, 10, 0, 32, 0, 32, 1, 125, 32, 1, 124, 11, 10, 0, 32, 0, 32, 1, 126, 32, 0, 124, 11, 12, 0, 32, 0, 32, 1, 32, 0, 32, 1, 84, 27, 11, 7, 0, 32, 0, 32, 1, 124, 11]

def terms := [minus first second, times first second, choose first second second first,
              plus (plus first first) second, plus (minus first second) second,
              plus (times first second) first, choose first second first second, plus first second]

-- The driver supplies the extractor output as data, never as Lean syntax.
def render : Expr → String
  | first => "first"
  | second => "second"
  | plus x y => "(plus " ++ render x ++ " " ++ render y ++ ")"
  | minus x y => "(minus " ++ render x ++ " " ++ render y ++ ")"
  | times x y => "(times " ++ render x ++ " " ++ render y ++ ")"
  | choose x y l r => "(choose " ++ render x ++ " " ++ render y ++ " " ++
      render l ++ " " ++ render r ++ ")"

theorem decoded : decode image = some (terms.map lower) := by decide +kernel

theorem executes (a b : Word) (name : String) (e : Expr)
    (h : terms[names.idxOf name]? = some e) :
    invoke image name a b = some (value a b e) := by
  have step := lower_correct a b e [] []
  rw [List.append_nil] at step
  simp [invoke, decoded, List.getElem?_map, h, step, run]

-- Transcription of the ten arithmetic and ordering obligations in the
-- source files. Both ordering implications include the equality case.
def result (name : String) (a b : Word) := (invoke image name a b).map BitVec.toNat

theorem contracts (a b : Word) :
    result "difference" a b = some ((a.toNat + 2^64 - b.toNat) % 2^64) ∧
    result "product" a b = some ((a.toNat * b.toNat) % 2^64) ∧
    (b.toNat ≤ a.toNat → result "larger" a b = some a.toNat) ∧
    (a.toNat ≤ b.toNat → result "larger" a b = some b.toNat) ∧
    result "double_plus" a b = some ((a.toNat + a.toNat + b.toNat) % 2^64) ∧
    result "undo" a b = some a.toNat ∧
    result "next_product" a b = some ((a.toNat * b.toNat + a.toNat) % 2^64) ∧
    (a.toNat ≤ b.toNat → result "minimum" a b = some a.toNat) ∧
    (b.toNat ≤ a.toNat → result "minimum" a b = some b.toNat) ∧
    result "add_words" a b = some ((a.toNat + b.toNat) % 2^64) := by
  unfold result
  rw [executes a b "difference" (minus first second) rfl,
      executes a b "product" (times first second) rfl,
      executes a b "larger" (choose first second second first) rfl,
      executes a b "double_plus" (plus (plus first first) second) rfl,
      executes a b "undo" (plus (minus first second) second) rfl,
      executes a b "next_product" (plus (times first second) first) rfl,
      executes a b "minimum" (choose first second first second) rfl,
      executes a b "add_words" (plus first second) rfl]
  have bound := b.isLt
  have sub : 2^64 - b.toNat + a.toNat = a.toNat + 2^64 - b.toNat := by omega
  simp only [value, BitVec.sub_add_cancel, Option.map_some, BitVec.toNat_add,
    BitVec.toNat_mul, BitVec.toNat_sub, sub, Nat.mod_add_mod, BitVec.ult]
  clear bound sub
  split
  · rename_i h
    have lt : a.toNat < b.toNat := of_decide_eq_true h
    simp <;> omega
  · rename_i h
    have ge : ¬ a.toNat < b.toNat := fun lt => h (decide_eq_true lt)
    simp <;> omega

-- The 56 possible single-index redirects all have distinct observations
-- on this pair of calls. One call can never distinguish every redirect.
def probe (name : String) :=
  (result name 3 9223372036854775815, result name 9223372036854775815 3)

theorem distinguish : (names.map probe).Nodup := by
  simp only [names, List.map_cons, List.map_nil, probe, result, invoke, decoded]
  decide +kernel

theorem one_insufficient (a b : Word) :
    result "undo" a b = result "larger" a b ∨
    result "undo" a b = result "minimum" a b := by
  obtain ⟨_, _, larger, _, _, undo, _, minimum, _, _⟩ := contracts a b
  rcases Nat.le_total b.toNat a.toNat with h | h
  · exact Or.inl (undo.trans (larger h).symm)
  · exact Or.inr (undo.trans (minimum h).symm)

#print axioms contracts
#print axioms distinguish
#print axioms one_insufficient
end Pilot
