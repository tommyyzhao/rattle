-- SPDX-License-Identifier: Apache-2.0
namespace Arguments
open Package (Bytes)

-- Store a word in little endian order. The scanner uses the ELF
-- reader, independently of the division used to construct the bytes.
def encode : Nat → Nat → Bytes
  | 0, _ => []
  | n+1, v => v%256 :: encode n (v/256)

def word := encode 8

theorem size (n v : Nat) : (encode n v).length = n := by
  induction n generalizing v with
  | zero => rfl
  | succ n ih => simp [encode,ih]

theorem read (n v : Nat) (tail : Bytes) (h : v < 256^n) :
    Elf.little (encode n v ++ tail) 0 n = v := by
  induction n generalizing v with
  | zero => simp at h; simp [Elf.little,h]
  | succ n ih =>
    have offset (x : Nat) (xs : Bytes) (p len : Nat) :
        Elf.little (x::xs) (p+1) len = Elf.little xs p len := by
      induction len generalizing p with
      | zero => rfl
      | succ len step => simp [Elf.little,step]
    have fit : v/256 < 256^n := by
      rw [Nat.div_lt_iff_lt_mul (by decide)]
      simpa [Nat.pow_succ] using h
    rw [encode,List.cons_append,Elf.little,offset,ih _ fit]
    simp
    omega

def strings : List Bytes → Bytes
  | [] => []
  | x::xs => x ++ 0::strings xs

def pointers (atByte : Nat) : List Bytes → Bytes
  | [] => word 0
  | x::xs => word atByte ++ pointers (atByte+x.length+1) xs

def env : Bytes := word 0 ++ word 6 ++ word 4096 ++ word 0 ++ word 0
def text (sp : Nat) (xs : List Bytes) := sp + (xs.length+7)*8
def frame (sp : Nat) (xs : List Bytes) : Bytes :=
  word xs.length ++ pointers (text sp xs) xs ++ env ++ strings xs

theorem slots (p : Nat) (xs : List Bytes) :
    (pointers p xs).length = (xs.length+1)*8 := by
  induction xs generalizing p with
  | nil => simp [pointers,word,size]
  | cons x xs ih => simp [pointers,word,size,ih]; omega

theorem extent (sp : Nat) (xs : List Bytes) :
    (frame sp xs).length = (xs.length+7)*8 + (strings xs).length := by
  simp [frame,env,slots,word,size]
  omega

-- Return the maximum nonzero pointer, address after the sentinel,
-- and remaining bytes. Stop at a real zero word, not fuel exhaustion.
def scan (fuel slot best : Nat) (xs : Bytes) : Option (Nat × Nat × Bytes) :=
  match fuel with
  | 0 => none
  | n+1 =>
    if xs.length < 8 then none else
    let ptr := Elf.little xs 0 8
    if ptr = 0 then some (best,slot+8,xs.drop 8)
    else scan n (slot+8) (max best ptr) (xs.drop 8)

theorem scanStep (p n slot best : Nat) (tail : Bytes) (fit : p < 2^64) :
    scan (n+1) slot best (word p ++ tail) =
      if p = 0 then some (best,slot+8,tail) else scan n (slot+8) (max best p) tail := by
  have drop : (word p ++ tail).drop 8 = tail := by
    simp [word,size]
  rw [scan,drop,word,read _ _ _ fit]
  simp [size]; omega

theorem lastSlot (xs : List Bytes) (x tail : Bytes) (p slot best : Nat)
    (nonzero : 0 < p) (ordered : best ≤ p) (fit : p+(strings xs).length < 2^64) :
    scan (xs.length+2) slot best (pointers p (xs++[x]) ++ tail) =
      some (p+(strings xs).length,slot+(xs.length+2)*8,tail) := by
  induction xs generalizing p slot best with
  | nil =>
    simp only [strings,List.length_nil,List.nil_append,pointers,List.append_assoc] at *
    rw [scanStep _ _ _ _ _ (by omega),ite_eq_right (by omega),
        scanStep _ _ _ _ _ (by decide)]
    simp [Nat.max_eq_right ordered]
  | cons y ys ih =>
    simp only [strings,List.length_append,List.length_cons] at fit
    simp only [List.cons_append,pointers,List.append_assoc,List.length_cons]
    rw [scanStep _ _ _ _ _ (by omega),ite_eq_right (by omega)]
    rw [ih _ _ _ (by omega) (by omega) (by omega)]
    simp [strings]; omega

def nul : Bytes → Nat
  | [] => 0
  | x::xs => if x = 0 then 0 else nul xs + 1

theorem terminated (x tail : Bytes) (ok : 0 ∉ x) :
    nul (x ++ 0::tail) = x.length := by
  induction x with
  | nil => rfl
  | cons h t ih =>
    simp only [List.mem_cons,not_or] at ok
    simp [nul,Ne.symm ok.1,ih ok.2]

theorem appendText (xs : List Bytes) (x : Bytes) :
    strings (xs++[x]) = strings xs ++ (x ++ [0]) := by
  induction xs with
  | nil => rfl
  | cons y ys ih => simp [strings,ih]

-- Nonempty argument vectors include the program name. The environment
-- starts immediately after the null pointer and is itself empty.
theorem startup (sp : Nat) (xs : List Bytes) (x : Bytes)
    (ok : 0 ∉ x) (fit : sp + (frame sp (xs++[x])).length ≤ 2^32) :
    let args := xs++[x]
    let bytes := frame sp args
    let high := text sp args + (strings xs).length
    Elf.little bytes 0 8 = args.length ∧
    scan (args.length+1) (sp+8) 0 (bytes.drop 8) =
      some (high,sp+(args.length+2)*8,env ++ strings args) ∧
    bytes.drop (high-sp) = x ++ [0] ∧
    high + nul (bytes.drop (high-sp)) + 1 = sp + bytes.length := by
  rw [extent,appendText] at fit
  simp only [List.length_append,List.length_cons,List.length_nil] at fit
  dsimp only
  have cut : (frame sp (xs++[x])).drop (text sp (xs++[x]) + (strings xs).length-sp) =
      x ++ [0] := by
    have len : (word (xs++[x]).length ++ pointers (text sp (xs++[x])) (xs++[x]) ++
        env ++ strings xs).length = text sp (xs++[x]) + (strings xs).length-sp := by
      simp [slots,env,word,size,text]; omega
    rw [frame,appendText,← List.append_assoc,← len,List.drop_left]
  refine ⟨?_,?_,cut,?_⟩
  · simp only [frame,word,List.append_assoc]
    apply read
    simp; omega
  · have start := lastSlot xs x (env ++ strings (xs++[x])) (text sp (xs++[x])) (sp+8) 0
      (by simp [text]; omega) (Nat.zero_le _) (by simp [text]; omega)
    simp only [frame,List.append_assoc,List.length_append,List.length_cons,List.length_nil]
    rw [show 8 = (word (xs.length+1)).length from (size 8 _).symm,List.drop_left]
    simp only [show (word (xs.length+1)).length = 8 from size 8 _,start]
    rw [show sp+8+(xs.length+2)*8 = sp+(xs.length+(0+1)+2)*8 by omega]
  · rw [cut,terminated x [] ok,extent,appendText]
    simp [text]; omega

theorem aux (tail : Bytes) :
    Elf.little (env++tail) 0 8 = 0 ∧ Elf.little (env++tail) 8 8 = 6 ∧
    Elf.little (env++tail) 16 8 = 4096 ∧ Elf.little (env++tail) 24 8 = 0 ∧
    Elf.little (env++tail) 32 8 = 0 := by
  have same (i : Nat) (h : i+8 ≤ 40) :
      Elf.little (env++tail) i 8 = Elf.little env i 8 := by
    have bound : i+8 ≤ env.length := by simpa [env,word,size] using h
    rw [← Elf.field _ i 8 env.length bound,List.take_left]
  rw [same 0 (by decide),same 8 (by decide),same 16 (by decide),
      same 24 (by decide),same 32 (by decide)]
  decide +kernel

theorem placed (loads : List Segments.Load) (xs : List Bytes)
    (fits : (frame (Elf.stack loads) xs).length ≤ 1024*1024)
    (limit : Elf.request loads ≤ 2^32) :
    Elf.stack loads % 16 = 0 ∧
    Elf.stack loads + (frame (Elf.stack loads) xs).length ≤ 2^32 ∧
    ∀ s ∈ loads, Package.base+s.addr+s.memsz ≤ Elf.stack loads := by
  refine ⟨?_,?_,?_⟩
  · unfold Elf.stack; omega
  · unfold Elf.request at limit; omega
  · intro s hs
    have gap := (Elf.room loads s hs).1
    omega

theorem splitText (left right : List Bytes) :
    strings (left++right) = strings left ++ strings right := by
  induction left with
  | nil => rfl
  | cons x xs ih => simp [strings,ih]

theorem skip (left right : List Bytes) (p : Nat) (tail : Bytes) :
    (pointers p (left++right) ++ tail).drop (8*left.length) =
      pointers (p+(strings left).length) right ++ tail := by
  induction left generalizing p with
  | nil => simp [strings]
  | cons x xs ih =>
    rw [List.cons_append,pointers,List.append_assoc,List.length_cons]
    rw [show 8*(xs.length+1) = (word p).length + 8*xs.length by simp [word,size]; omega,
        ← List.drop_drop,List.drop_left,ih]
    simp [strings,Nat.add_assoc,Nat.add_comm,Nat.add_left_comm]

-- Every pointer in the table, including interior empty arguments.
theorem argument (sp : Nat) (left right : List Bytes) (x : Bytes)
    (ok : 0 ∉ x) (fit : sp + (frame sp (left++x::right)).length ≤ 2^32) :
    let args := left++x::right
    let bytes := frame sp args
    let ptr := text sp args + (strings left).length
    Elf.little (bytes.drop (8+8*left.length)) 0 8 = ptr ∧
    bytes.drop (ptr-sp) = x ++ 0::strings right ∧
    nul (bytes.drop (ptr-sp)) = x.length := by
  dsimp only
  have cut : (frame sp (left++x::right)).drop
      (text sp (left++x::right) + (strings left).length-sp) = x ++ 0::strings right := by
    have len : (word (left++x::right).length ++
        pointers (text sp (left++x::right)) (left++x::right) ++ env ++ strings left).length =
        text sp (left++x::right) + (strings left).length-sp := by
      simp [slots,env,word,size,text]; omega
    rw [frame,splitText,← List.append_assoc,← len,List.drop_left,strings]
  rw [cut]
  refine ⟨?_,rfl,terminated x _ ok⟩
  rw [extent,splitText] at fit
  rw [frame,List.append_assoc,List.append_assoc,← List.drop_drop]
  have drop (n : Nat) (tail : Bytes) : (word n ++ tail).drop 8 = tail := by simp [word,size]
  rw [drop,skip,pointers,List.append_assoc,word,read]
  simp only [List.length_append] at fit
  simp only [text,List.length_append]
  omega

#print axioms size
#print axioms read
#print axioms slots
#print axioms extent
#print axioms scanStep
#print axioms lastSlot
#print axioms terminated
#print axioms appendText
#print axioms startup
#print axioms aux
#print axioms placed
#print axioms splitText
#print axioms skip
#print axioms argument
end Arguments
