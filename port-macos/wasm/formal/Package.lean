-- SPDX-License-Identifier: Apache-2.0
import Std

namespace Package
-- Model of the one active data segment appended by host.mjs. Bytes are
-- naturals and lengths are bounded by the initial 128 MiB memory.
abbrev Bytes := List Nat
def base := 4194304
def capacity := 134217728

def emit : Nat → Nat → Bytes
  | 0, _ => []
  | k+1, n => if n < 128 then [n] else (n%128 + 128) :: emit k (n/128)

def read : Nat → Bytes → Option (Nat × Bytes)
  | 0, _ | _, [] => none
  | k+1, x :: xs => do
    guard (x < 256)
    if x < 128 then return (x,xs)
    let (hi,rest) ← read k xs
    return (x-128 + 128*hi,rest)

theorem roundtrip (k n : Nat) (tail : Bytes) (h : n < 128^k) (pos : 0 < k) :
    read k (emit k n ++ tail) = some (n,tail) := by
  induction k generalizing n with
  | zero => omega
  | succ k ih =>
    rw [Nat.pow_succ] at h
    by_cases small : n < 128
    · have byte : n < 256 := by omega
      simp [guard, emit, read, byte, small]
    · have byte : n % 128 + 128 < 256 := by omega
      have high : ¬ n % 128 + 128 < 128 := by omega
      have kp : 0 < k := by
        apply Nat.pos_of_ne_zero
        intro zero
        clear pos
        subst k
        simp at h
        omega
      have recStep := ih (n/128) (by omega) kp
      simp [guard, emit, read, byte, small, high, recStep, Nat.mod_add_div]

theorem length_bound (k n : Nat) : (emit k n).length ≤ k := by
  induction k generalizing n with
  | zero => simp [emit]
  | succ k ih =>
    simp only [emit]
    split
    · simp
    · simpa using ih (n/128)

-- Count one, active memory 0, i32.const +4194304 in signed LEB, end.
def tag : Bytes := [1,0,65] ++ emit 4 base ++ [11]

-- For the one supported address the final byte has sign bit 0. Decode
-- the four signed groups explicitly, independently of the unsigned emitter.
def offset : Bytes → Option (Nat × Bytes)
  | a :: b :: c :: d :: 11 :: rest => do
    guard (128 ≤ a ∧ a < 256 ∧ 128 ≤ b ∧ b < 256 ∧
           128 ≤ c ∧ c < 256 ∧ d < 64)
    return (a-128 + (b-128)*128 + (c-128)*16384 + d*2097152, rest)
  | _ => none

theorem address (tail : Bytes) :
    offset (emit 4 base ++ 11 :: tail) = some (base, tail) := by rfl

def segment (file : Bytes) : Bytes :=
  let data := tag ++ emit 4 file.length ++ file
  11 :: (emit 4 data.length ++ data)

def decode : Bytes → Option Bytes
  | 11 :: xs => do
    let (size, data) ← read 4 xs
    guard (size = data.length)
    let 1 :: 0 :: 65 :: addr := data | none
    let (dest, payload) ← offset addr
    guard (dest = base)
    let (n, file) ← read 4 payload
    guard (n = file.length ∧ base + n ≤ capacity)
    return file
  | _ => none

theorem payload (file : Bytes) (fit : base + file.length ≤ capacity) :
    decode (segment file) = some file := by
  have size : file.length < 128^4 := by unfold base capacity at fit; omega
  have full : (tag ++ emit 4 file.length ++ file).length < 128^4 := by
    have len := length_bound 4 file.length
    simp only [List.length_append, show tag.length = 8 from rfl]
    unfold base capacity at fit
    omega
  dsimp only [segment]
  rw [decode, roundtrip 4 _ _ full (by decide)]
  simp [guard, tag, List.append_assoc, address, roundtrip 4 _ _ size (by decide), fit]

-- The runtime prefix is supplied separately. Active segment initialization
-- overwrites its own range only. No start function or guest is run here.
def init (runtime wasm : Bytes) (old : Nat → Nat) : Option (Nat → Nat) := do
  guard (wasm.take runtime.length = runtime)
  let file ← decode (wasm.drop runtime.length)
  return fun i => if i < base then old i else file[i-base]?.getD (old i)

-- The readback conditions are sufficient even without trusting the writer.
theorem checked (runtime wasm file : Bytes) (old : Nat → Nat)
    (prefixOK : wasm.take runtime.length = runtime)
    (fileOK : decode (wasm.drop runtime.length) = some file) :
    ∃ mem, init runtime wasm old = some mem ∧
      (∀ j (h : j < file.length), mem (base+j) = file[j]) ∧
      (∀ i, i < base ∨ base + file.length ≤ i → mem i = old i) := by
  simp [guard, init, prefixOK, fileOK]
  constructor
  · intro j h
    simp [h, show ¬base+j < base by omega]
  · intro i h
    intro ge
    have out : file.length ≤ i-base := by omega
    simp [List.getElem?_eq_none out]

theorem loaded (runtime file : Bytes) (old : Nat → Nat)
    (fit : base + file.length ≤ capacity) :
    ∃ mem, init runtime (runtime ++ segment file) old = some mem ∧
      (∀ j (h : j < file.length), mem (base+j) = file[j]) ∧
      (∀ i, i < base ∨ base + file.length ≤ i → mem i = old i) := by
  apply checked
  · simp
  · simpa using payload file fit

#print axioms loaded
end Package
