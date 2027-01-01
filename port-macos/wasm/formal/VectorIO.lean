-- SPDX-License-Identifier: Apache-2.0
-- Read a snapshot of the request list. A segment describes the requested
-- bytes and the result that would be returned if its callback were reached.
namespace VectorIO

structure Segment where
  data : List Nat
  result : Int
  deriving DecidableEq

-- The guard in host.mjs rejects impossible successful callback counts.
def Valid (xs : List Segment) := ∀ e ∈ xs, e.result ≤ e.data.length

-- Model the numeric accumulator, including total || errno.
def run (live : Bool) (total : Nat) : List Segment → Int
  | [] => total
  | e :: es =>
    if e.data.length = 0 then run live total es
    else if e.result < 0 then if total = 0 then e.result else total
    else if live ∨ e.result < e.data.length then total + e.result
    else run live (total + e.result.toNat) es

-- Independent byte semantics. Empty entries are not operations. Take a
-- full segment only when continuation is allowed, else take its prefix.
def delivered (live : Bool) : List Segment → List Nat
  | [] => []
  | e :: es =>
    if e.data.length = 0 then delivered live es
    else if !live ∧ e.result = e.data.length then e.data ++ delivered live es
    else e.data.take e.result.toNat

def first : List Segment → Int
  | [] => 0
  | e :: es => if e.data.length = 0 then first es else e.result

theorem ordered (live : Bool) (xs : List Segment) :
    ∃ rest, delivered live xs ++ rest = xs.flatMap Segment.data := by
  induction xs with
  | nil => exact ⟨[], rfl⟩
  | cons e es ih =>
    obtain ⟨tail, eq⟩ := ih
    rw [delivered, List.flatMap_cons]
    split
    · rename_i h
      exact ⟨tail, by rw [eq, List.length_eq_zero_iff.mp h, List.nil_append]⟩
    · split
      · exact ⟨tail, by rw [List.append_assoc, eq]⟩
      · exact ⟨e.data.drop e.result.toNat ++ es.flatMap Segment.data,
          by rw [← List.append_assoc, List.take_append_drop]⟩

theorem accounting (live : Bool) (xs : List Segment) (total : Nat) (ok : Valid xs) :
    run live total xs = if total = 0 ∧ first xs < 0 then first xs
      else ↑(total + (delivered live xs).length) := by
  induction xs generalizing total with
  | nil => simp [run, first, delivered]
  | cons e es ih =>
    have bound := ok e (by simp)
    have tail : Valid es := fun a ha => ok a (by simp [ha])
    rw [run, first, delivered]
    by_cases z : e.data.length = 0
    · simpa [z] using ih total tail
    simp only [z, ↓reduceIte]
    by_cases neg : e.result < 0
    · have ne : e.result ≠ ↑e.data.length := by omega
      have no : e.result.toNat = 0 := by omega
      simp [neg, ne, no]
    by_cases full : e.result = ↑e.data.length
    · cases live
      · have pos : total + e.result.toNat ≠ 0 := by omega
        rw [ite_eq_right neg, ite_eq_right (by simp [full]), ih _ tail]
        simp [full, z, Nat.add_assoc] <;> omega
      · simp [full] <;> omega
    · have lt : e.result < ↑e.data.length := by omega
      simp [neg, lt, full]
      omega

-- After a nonempty complete slice on a blocking stream the suffix
-- cannot affect either the bytes or the reported count.
theorem stream (e : Segment) (es : List Segment) (nonempty : e.data.length ≠ 0)
    (full : e.result = ↑e.data.length) :
    delivered true (e::es) = e.data ∧ run true 0 (e::es) = e.data.length := by
  simp [delivered, run, nonempty, full]

-- An error after progress returns that progress. The suffix is unobserved.
theorem afterError (e : Segment) (es : List Segment) (total : Nat) (live : Bool)
    (nz : e.data.length ≠ 0) (err : e.result < 0) (progress : total ≠ 0) :
    run live total (e::es) = ↑total ∧ delivered live (e::es) = [] := by
  have ne : e.result ≠ ↑e.data.length := by omega
  have no : e.result.toNat = 0 := by omega
  simp [run, delivered, nz, err, progress, ne, no]

#print axioms ordered
#print axioms accounting
#print axioms stream
#print axioms afterError
end VectorIO

namespace VectorIO

-- The snapshot is taken from the memory at syscall entry. The evolving
-- destination memory does not participate in any later descriptor fetch.
def snapshot (mem : List Nat) (table count : Nat) :=
  ((mem.drop table).take (16*count))

theorem descriptor (mem : List Nat) (table count i byte : Nat)
    (fits : table + 16*count ≤ mem.length) (entry : i < count) (field : byte < 16) :
    (snapshot mem table count).length = 16*count ∧
    (snapshot mem table count)[16*i+byte]? = mem[table+(16*i+byte)]? := by
  have len : (snapshot mem table count).length = 16*count := by
    simp [snapshot]
    omega
  have lt : 16*i+byte < (snapshot mem table count).length := by omega
  refine ⟨len, ?_⟩
  rw [List.getElem?_eq_getElem lt, List.getElem?_eq_getElem (by omega)]
  simp [snapshot]

-- Every nonnegative count selects exactly that many bytes of the
-- original logical vector. In particular no later segment can fill
-- the gap left by a short callback.
theorem exactBytes (live : Bool) (xs : List Segment) (ok : Valid xs) :
    delivered live xs = (xs.flatMap Segment.data).take (run live 0 xs).toNat := by
  obtain ⟨rest, eq⟩ := ordered live xs
  rw [← eq, accounting live xs 0 ok]
  by_cases err : first xs < 0
  · have empty : delivered live xs = [] := by
      clear eq rest ok
      induction xs with
      | nil => rfl
      | cons e es ih =>
        rw [first] at err
        rw [delivered]
        by_cases h : e.data.length = 0
        · simp [h] at err
          simp [h, ih err]
        simp [h] at err
        have no : e.result.toNat = 0 := by omega
        have ne : e.result ≠ ↑e.data.length := by omega
        simp [h, no, ne]
    have z : (first xs).toNat = 0 := by omega
    simp [err, empty, z]
  · simp [err]

#print axioms descriptor
#print axioms exactBytes
end VectorIO
