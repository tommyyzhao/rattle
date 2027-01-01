-- SPDX-License-Identifier: Apache-2.0
-- Checked after Package, Branches and Trace by check.py.
namespace Boundary

-- The signed representative of an unsigned Wasm32 address, as in at|0.
def repr32 (x : Int) := if x < 2^31 then x else x - 2^32

def readAddress (xs : List Int) : Option (Int × List Int) := do
  let (v, rest) ← Branches.read xs
  guard (-(2^31) ≤ v ∧ v < 2^31)
  return (v % 2^32, rest)

theorem literal (x : Int) (lo : 0 ≤ x) (hi : x < 2^32) (rest : List Int) :
    readAddress (Branches.encode 5 (repr32 x) ++ rest) = some (x, rest) := by
  have h : -(2^31) ≤ repr32 x ∧ repr32 x < 2^31 := by
    unfold repr32
    split <;> omega
  have eq : repr32 x % 2^32 = x := by
    unfold repr32
    split <;> omega
  rw [readAddress, Branches.roundtrip 4 _ _ (by omega)]
  simp at h eq
  simp [guard, h, eq]

-- A load of a little-endian instruction fetches all four bytes, including
-- at the final possible start. No zero-padding assumption on old memory.
def fetch (mem : Nat → Nat) (pc : Nat) :=
  mem pc + 256 * mem (pc+1) + 65536 * mem (pc+2) + 16777216 * mem (pc+3)

def fileWord (file : List Nat) (off : Nat) :=
  fetch (fun i => file[i]?.getD 0) off

theorem fetch_loaded (runtime file : List Nat) (old : Nat → Nat)
    (fit : Package.base + file.length ≤ Package.capacity) :
    ∃ mem, Package.init runtime (runtime ++ Package.segment file) old = some mem ∧
      (∀ i, i+4 ≤ file.length → fetch mem (Package.base+i) = fileWord file i) ∧
      (∀ i, i < Package.base ∨ Package.base + file.length ≤ i → mem i = old i) := by
  obtain ⟨mem, init, within, outside⟩ := Package.loaded runtime file old fit
  refine ⟨mem, init, ?_, outside⟩
  intro i bound
  simp [fileWord, fetch, Nat.add_assoc, within, show i < file.length by omega,
    show i+1 < file.length by omega, show i+2 < file.length by omega,
    show i+3 < file.length by omega]

-- The packager's bounds on the signed entry target imply a complete first
-- instruction fetch at the interpreter's wrapped architectural address.
theorem entry (runtime file : List Nat) (old : Nat → Nat)
    (fit : Package.base + file.length ≤ Package.capacity)
    (off : Nat) (stub : off+4 ≤ file.length)
    (target : Nat) (inside : target+4 ≤ file.length)
    (accepted : (target : Int) = off + Branches.sx (fileWord file off) 26 * 4) :
    ∃ mem, Package.init runtime (runtime ++ Package.segment file) old = some mem ∧
      fetch mem (Package.base+target) = fileWord file target ∧
      Branches.address (Package.base+off : Nat)
        (Branches.displacement (fetch mem (Package.base+off)) 26) = (Package.base+target : Nat) := by
  obtain ⟨mem, init, read, _⟩ := fetch_loaded runtime file old fit
  refine ⟨mem, init, read target inside, ?_⟩
  rw [read off stub, Branches.address, ← Branches.signed _ _ (Or.inr rfl)]
  unfold Package.capacity at fit
  omega

-- Output is a sequence of bytes. A rejected request has no successor.
structure Output where
  stdout : List Nat
  stderr : List Nat
  deriving DecidableEq

def write (limit : Nat) (o : Output) (fd : Nat) (bs : List Nat) : Option Output :=
  if o.stdout.length + o.stderr.length + bs.length > limit then none
  else if fd = 1 then some {o with stdout := o.stdout ++ bs}
  else if fd = 2 then some {o with stderr := o.stderr ++ bs}
  else none

theorem output (limit : Nat) (o : Output) (fd : Nat) (bs : List Nat)
    (dest : fd = 1 ∨ fd = 2) :
    (write limit o fd bs = none ↔ limit < o.stdout.length + o.stderr.length + bs.length) ∧
    (∀ done, write limit o fd bs = some done →
      done.stdout.length + done.stderr.length = o.stdout.length + o.stderr.length + bs.length ∧
      done.stdout.length + done.stderr.length ≤ limit ∧
      (fd = 1 → done.stderr = o.stderr) ∧ (fd = 2 → done.stdout = o.stdout)) := by
  rcases dest with rfl | rfl <;> unfold write <;> split <;> simp_all <;> omega

#print axioms literal
#print axioms entry
#print axioms output
end Boundary

namespace Frame
abbrev Word := BitVec 64
abbrev Bank := Nat → Word

-- Context byte offsets. The working locals are 1..31. X31 is a zero
-- source and a discarded destination. Local zero is always live fuel.
def enter (mem : Bank) (fuel : Word) : Bank := fun k =>
  if k = 0 then fuel else mem ((k-1)*8)

def commit (old locals : Bank) : Bank := fun off =>
  if off < 248 ∧ off % 8 = 0 then locals (off/8+1) else old off

def operand (mem : Bank) (n : Nat) : Word := if n = 31 then 0 else mem (8*n)

def interp (mem : Bank) (w : Nat) : Bank :=
  let src := operand mem (w/32%32)
  let imm := BitVec.ofNat 64 ((w/1024%4096) * (if w/4194304%2 = 1 then 4096 else 1))
  let result := if w/1073741824%2 = 1 then src - imm else src + imm
  fun off => if w%32 ≠ 31 ∧ off = 8*(w%32) then result else mem off

-- Stack effects of local.get/i64.const, binary operation and local.set.
-- Decode the literal through the signed reader, including its suffix.
def execute (locals : Bank) : List Int → Option Bank
  | 32 :: k :: 66 :: rest => do
    let (n, suffix) ← Branches.read rest
    let [op, 33, d] := suffix | none
    guard (op = 124 ∨ op = 125)
    let rhs := BitVec.ofInt 64 n
    let result := if op = 124 then locals k.toNat + rhs else locals k.toNat - rhs
    return fun i => if i = d.toNat then result else locals i
  | 66 :: 0 :: 66 :: rest => executeZero locals rest
  | [] => some locals
  | _ => none
where
  executeZero (ls : Bank) (rest : List Int) : Option Bank := do
    let (n, suffix) ← Branches.read rest
    let [op, 33, d] := suffix | none
    guard (op = 124 ∨ op = 125)
    let rhs := BitVec.ofInt 64 n
    let result := if op = 124 then rhs else 0 - rhs
    return fun i => if i = d.toNat then result else ls i

def emit (w : Nat) : List Int :=
  let r := w/32%32
  let amount := (w/1024%4096) * (if w/4194304%2 = 1 then 4096 else 1)
  if w%32 = 31 then [] else
    (if r = 31 then [66,0] else [32, (r : Int)+1]) ++
    [66] ++ Branches.encode 5 amount ++
    [if w/1073741824%2 = 1 then 125 else 124,33,((w%32 : Nat) : Int)+1]

theorem roundtrip (mem : Bank) (fuel : Word) :
    commit mem (enter mem fuel) = mem := by
  funext off
  simp only [commit, enter]
  split
  · simp
    congr 1
    omega
  · rfl

theorem arithmetic (mem : Bank) (fuel : Word) (w : Nat) :
    ∃ ls, execute (enter mem fuel) (emit w) = some ls ∧
      ls 0 = fuel ∧ commit mem ls = interp mem w ∧ ls = enter (interp mem w) fuel := by
  let amount := (w/1024%4096) * (if w/4194304%2 = 1 then 4096 else 1)
  have range : -(64*128^4) ≤ (amount : Int) ∧ (amount : Int) < 64*128^4 := by
    unfold amount
    split <;> omega
  have read := Branches.roundtrip 4 amount
    [if w/1073741824%2 = 1 then 125 else 124,33,((w%32 : Nat) : Int)+1] range
  by_cases drop : w%32 = 31
  · exact ⟨enter mem fuel, by simp [emit, drop, execute], rfl,
      by simpa [interp, drop] using roundtrip mem fuel, by simp [interp, drop]⟩
  have frame (v : Word) :
      commit mem (fun i => if i = w%32+1 then v else enter mem fuel i) =
        fun off => if off = 8*(w%32) then v else mem off := by
    funext off
    by_cases same : off = 8*(w%32)
    · subst off
      simp [commit, show 8*(w%32) < 248 by omega]
    · rw [ite_eq_right same]
      simp only [commit]
      split
      · rw [ite_eq_right (show off/8+1 ≠ w%32+1 by omega)]
        simp [enter]
        congr 1
        omega
      · rfl
  have update (v : Word) :
      (fun i => if i = w%32+1 then v else enter mem fuel i) =
      enter (fun off => if off = 8*(w%32) then v else mem off) fuel := by
    funext i
    cases i with
    | zero => simp [enter]
    | succ i => simp [enter, show i * 8 = 8 * (w%32) ↔ i = w%32 by omega]
  have get (k : Nat) : enter mem fuel (k+1) = mem (8*k) := by simp [enter, Nat.mul_comm]
  have zero : enter mem fuel 0 = fuel := rfl
  have src : ((w : Int) / 32 % 32 + 1).toNat = w/32%32+1 := by omega
  have idx (d : Nat) : ((d : Int) % 32 + 1).toNat = d%32+1 := by omega
  have lit : BitVec.ofInt 64 ((w : Int) / 1024 % 4096 * ↑(if w/4194304%2 = 1 then 4096 else 1 : Nat)) =
      BitVec.ofNat 64 amount := by
    have e : (w : Int) / 1024 % 4096 * ↑(if w/4194304%2 = 1 then 4096 else 1 : Nat) = (amount : Int) := by
      unfold amount
      split <;> omega
    rw [e, BitVec.ofInt_natCast]
  unfold amount at read lit
  by_cases zr : w/32%32 = 31 <;> by_cases sub : w/1073741824%2 = 1 <;>
    simp [sub] at read <;>
    simp [emit, drop, zr, sub, execute, execute.executeZero, read, guard, frame,
      interp, operand, get, zero, idx, src, lit] <;> exact update _

#print axioms arithmetic
end Frame

namespace Frame

def trace : List (List Int) → Bank → Option Bank
  | [], locals => some locals
  | code :: rest, locals => (execute locals code).bind (trace rest)

def interpret (ws : List Nat) (mem : Bank) := ws.foldl interp mem

-- No reloading between instructions. A later source can be the destination
-- of any earlier instruction, even when the same register is overwritten.
theorem sequence (ws : List Nat) (mem : Bank) (fuel : Word) :
    trace (ws.map emit) (enter mem fuel) = some (enter (interpret ws mem) fuel) := by
  induction ws generalizing mem with
  | nil => rfl
  | cons w ws ih =>
    obtain ⟨ls, run, _, _, eq⟩ := arithmetic mem fuel w
    rw [List.map_cons, trace, run, eq]
    exact ih (interp mem w)

theorem leavesOutside (ws : List Nat) (mem : Bank) (off : Nat)
    (out : 248 ≤ off ∨ off % 8 ≠ 0) : interpret ws mem off = mem off := by
  induction ws generalizing mem with
  | nil => rfl
  | cons w ws ih =>
    change interpret ws (interp mem w) off = mem off
    rw [ih]
    simp [interp, show ¬(w%32 ≠ 31 ∧ off = 8*(w%32)) by omega]

theorem writeback (ws : List Nat) (mem : Bank) (fuel : Word) :
    (trace (ws.map emit) (enter mem fuel)).map (commit mem) = some (interpret ws mem) := by
  rw [sequence, Option.map_some]
  congr 1
  funext off
  simp only [commit]
  split
  · simp [enter]
    congr 1
    omega
  · exact (leavesOutside ws mem off (by omega)).symm

#print axioms sequence
#print axioms writeback
end Frame

namespace Linked
open Boundary Frame

-- A successfully packaged straight-line arithmetic block. Only instructions
-- covered by Frame.interp may occur in the selected range. The last
-- instruction is a direct branch back to the head.
def arithmeticWord (w : Nat) : Bool :=
  w / 2^24 == 0x91 || w / 2^24 == 0xd1

def slice (read : Nat → Nat) (start count : Nat) :=
  (List.range count).map fun i => read (start + 4*i)

def turn (ws : List Nat) (bank : Bank) (fuel : Word) : Option (Bank × Word) := do
  guard (ws.all arithmeticWord && decide (ws.length+1 ≤ fuel.toNat))
  let ls ← trace (ws.map emit) (enter bank fuel)
  return (commit bank ls, ls 0 - BitVec.ofNat 64 (ws.length+1))

theorem block (runtime file : List Nat) (old : Nat → Nat)
    (fit : Package.base + file.length ≤ Package.capacity)
    (start count : Nat) (within : start + 4*count + 4 ≤ file.length)
    (bank : Bank) (fuel : Word) (enough : count+1 ≤ fuel.toNat)
    (accepted : (slice (fileWord file) start count).all arithmeticWord = true)
    (back : fileWord file (start+4*count) = 0x18000000 - count)
    (nonempty : 0 < count) (short : count ≤ 511) :
    ∃ mem left, Package.init runtime (runtime ++ Package.segment file) old = some mem ∧
      turn (slice (fetch mem) (Package.base+start) count) bank fuel =
        some (interpret (slice (fileWord file) start count) bank, left) ∧
      left.toNat + (count+1) = fuel.toNat ∧
      (Package.base+start+4*count : Nat) +
        Branches.sx (fetch mem (Package.base+start+4*count)) 26 * 4 =
        (Package.base+start : Nat) := by
  obtain ⟨mem, init, read, _⟩ := fetch_loaded runtime file old fit
  have same : slice (fetch mem) (Package.base+start) count = slice (fileWord file) start count := by
    apply List.map_congr_left
    intro i hi
    rw [Nat.add_assoc]
    exact read _ (by have := List.mem_range.mp hi; omega)
  refine ⟨mem, fuel - BitVec.ofNat 64 (count+1), init, ?_, ?_, ?_⟩
  · rw [same, turn, sequence]
    have len : (slice (fileWord file) start count).length = count := by simp [slice]
    have store := writeback (slice (fileWord file) start count) bank fuel
    rw [sequence, Option.map_some, Option.some.injEq] at store
    simp [guard, len, accepted, enough, store, show ∀ m, enter m fuel 0 = fuel from fun _ => rfl]
  · exact Trace.exact_sub (count+1) fuel .backedge (by omega) trivial enough
  · rw [Nat.add_assoc, read _ within, back, Branches.signed _ _ (Or.inr rfl)]
    simp [Branches.displacement]
    split <;> omega

#print axioms block
end Linked

namespace Countdown
open Frame Boundary

def ops : List Nat := [0x91000421, 0xd1000463]

-- Project only X1 and X3 after executing the two arithmetic instructions.
-- A fresh choice is allowed on every visit to the loop head.
def advance (jit : Bool) (bank : Bank) (gas : Word) : Option Bank :=
  if jit then (trace (ops.map emit) (enter bank gas)).map (commit bank)
  else some (interpret ops bank)

theorem pair (jit : Bool) (bank : Bank) (gas : Word) :
    advance jit bank gas = some (interpret ops bank) ∧
    interpret ops bank 8 = bank 8 + 1 ∧ interpret ops bank 24 = bank 24 - 1 := by
  rw [advance, writeback]
  exact ⟨by simp, rfl, rfl⟩

def decideNext (bank : Bank) :=
  Compare.step 0xb5ffffc3 (fun i => bank (8*i)) 4194464 4194456 2

theorem backedge (bank : Bank) :
    decideNext bank = some (if (bank 24).toNat = 0 then
      (⟨4194468,3⟩ : Branches.Outcome) else ⟨4194456,0⟩) := by
  unfold decideNext
  rw [Compare.branch _ (by decide) (by decide) _ _ _ _ (by decide) (by decide) (by decide)]
  simp [Compare.taken, Branches.displacement]
  split <;> simp_all

-- A taken backedge settles the deferred charge at the end of the trace.
-- At fallthrough the branch itself has already charged all three words.
def charge (out : Branches.Outcome) := if out.charged = 0 then 3 else out.charged

inductive Runs (choose : Nat → Bool) : Bank → Nat → Word → Nat → Prop where
  | last (bank next gas)
      (step : advance (choose gas) bank (BitVec.ofNat 64 gas) = some next)
      (branch : decideNext next = some ⟨4194468,3⟩) (fit : 3 ≤ gas) :
      Runs choose bank gas (next 8) (gas - charge ⟨4194468,3⟩)
  | more (bank next gas result left)
      (step : advance (choose gas) bank (BitVec.ofNat 64 gas) = some next)
      (branch : decideNext next = some ⟨4194456,0⟩) (fit : 3 ≤ gas)
      (rest : Runs choose next (gas - charge ⟨4194456,0⟩) result left) :
      Runs choose bank gas result left

theorem iterations (choose : Nat → Bool) (n : Nat) (bank : Bank) (gas : Nat)
    (counter : (bank 24).toNat = n+1) (budget : 3*(n+1) ≤ gas) :
    Runs choose bank gas (bank 8 + BitVec.ofNat 64 (n+1)) (gas-3*(n+1)) := by
  induction n generalizing bank gas
  all_goals
    obtain ⟨step, x, y⟩ := pair (choose gas) bank (BitVec.ofNat 64 gas)
    have remaining := congrArg BitVec.toNat y
    rw [BitVec.toNat_sub, counter, show (1 : Word).toNat = 1 from rfl] at remaining
    have bound := (bank 24).isLt
  case zero =>
    have rem0 : (interpret ops bank 24).toNat = 0 := by omega
    rw [← show interpret ops bank 8 = bank 8 + BitVec.ofNat 64 (0+1) from x]
    exact Runs.last _ _ _ step (by rw [backedge, rem0]; rfl) budget
  case succ n ih =>
    have remS : (interpret ops bank 24).toNat = n+1 := by omega
    have recStep := ih (interpret ops bank) (gas-3) remS (by omega)
    rw [x, BitVec.add_assoc, show (1 : Word) + BitVec.ofNat 64 (n+1) = BitVec.ofNat 64 (n+1+1)
      by rw [BitVec.add_comm]; exact (BitVec.ofNat_add ..).symm,
      show gas-3-3*(n+1) = gas-3*(n+1+1) by omega] at recStep
    exact Runs.more _ _ _ _ _ step (by rw [backedge, remS]; simp) (by omega) recStep

#print axioms iterations
end Countdown

namespace Countdown
open Frame Boundary

theorem unique {choose : Nat → Bool} {bank : Bank} {gas : Nat} {v : Word} {left : Nat}
    (run : Runs choose bank gas v left) :
    ∀ {other rest}, Runs choose bank gas other rest → v = other ∧ left = rest := by
  induction run with
  | last bank next gas step branch fit =>
    intro other rest h
    cases h <;> simp_all
  | more bank next gas result left step branch fit rest ih =>
    intro other left' h
    cases h <;> simp_all
    apply ih
    assumption

-- STRB stores the low byte. The ABI write observes that byte and Linux
-- exit selects the low byte of X7 after the X1-to-X7 move.
def finish (o : Output) (limit : Nat) (x : Word) : Option (Output × Nat) := do
  let out ← write limit o 1 [(x.truncate 8).toNat]
  return (out, x.toNat % 256)

theorem observable (choose : Nat → Bool) (bank : Bank) (n gas : Nat)
    (initial : bank 8 = 0) (counter : (bank 24).toNat = n+1)
    (enough : 3*(n+1) ≤ gas) :
    ∃ value, Runs choose bank gas value (gas-3*(n+1)) ∧
      (∀ x left, Runs choose bank gas x left → x = value ∧ left + 3*(n+1) = gas) ∧
      finish ⟨[],[]⟩ 1 value = some (⟨[(n+1)%256], []⟩, (n+1)%256) ∧
      finish ⟨[],[]⟩ 0 value = none := by
  have run := iterations choose n bank gas counter enough
  simp [initial] at run
  refine ⟨_, run, ?_, ?_, ?_⟩
  · intro x left r
    have eq := unique r run
    exact ⟨eq.1, by omega⟩
  · have lt := (bank 24).isLt
    have small : n+1 < 2^64 := by omega
    simp [finish, write, BitVec.toNat_ofNat, Nat.mod_eq_of_lt small]
  · rfl

#print axioms observable
end Countdown

namespace Checkpoint

-- Each list element is a 64 KiB page of the compiler from offset 2 MiB.
-- An omitted page is read from zero-filled fresh memory. Saving a nonzero
-- page copies its bytes, rather than retaining views into a running VM.
abbrev Page := List (BitVec 8)
def zeroPage : Page := List.replicate 65536 0

def save : Nat → List Page → List (Nat × Page)
  | _, [] => []
  | k, p :: ps =>
    if p = zeroPage then save (k+1) ps else (k,p) :: save (k+1) ps

def replay : Nat → Nat → List (Nat × Page) → List Page
  | _, 0, _ => []
  | k, n+1, [] => zeroPage :: replay (k+1) n []
  | k, n+1, (j,p) :: rest =>
    if j = k then p :: replay (k+1) n rest
    else zeroPage :: replay (k+1) n ((j,p) :: rest)

theorem ordered (k : Nat) (ps : List Page) (j : Nat) (p : Page) (xs : List (Nat × Page))
    (h : save k ps = (j,p) :: xs) : k ≤ j := by
  induction ps generalizing k with
  | nil => simp [save] at h
  | cons q qs ih =>
    rw [save] at h
    split at h
    · have := ih _ h
      omega
    · simp at h
      omega

theorem restore (ps : List Page) (k : Nat) :
    replay k ps.length (save k ps) = ps := by
  induction ps generalizing k with
  | nil => rfl
  | cons p ps ih =>
    rw [save, List.length_cons]
    split
    · subst p
      have recStep := ih (k+1)
      cases h : save (k+1) ps with
      | nil => rw [h] at recStep; rw [replay, recStep]
      | cons pair rest =>
        obtain ⟨j,q⟩ := pair
        have lt := ordered _ _ _ _ _ h
        rw [h] at recStep
        rw [replay, ite_eq_right (by omega), recStep]
    · rw [replay, ite_eq_left rfl, ih]

-- The same continuation can observe a different source tree on every
-- restart. This statement is conditional on prefix independence and a
-- replayable suspended syscall. It does not assume successful compilation.
structure State where
  pages : List Page
  next : Nat
  descriptor : Nat

def resume (s : State) : State :=
  ⟨replay 32 s.pages.length (save 32 s.pages), s.next, s.descriptor⟩

theorem edits {Files Result : Type} (s : State) (compile : State → Files → Result)
    (sources : List Files) :
    sources.map (compile (resume s)) = sources.map (compile s) := by
  simp [resume, restore]

#print axioms restore
#print axioms edits
end Checkpoint

namespace Streams
open Boundary

-- These events have already passed the guest-memory bounds check. The
-- order may be any interleaving of completed stdout and stderr writes.
structure Event where
  error : Bool
  bytes : List Nat

def collect (stream : Bool) : List Event → List Nat
  | [] => []
  | e :: es => if e.error = stream then e.bytes ++ collect stream es else collect stream es

def replay (limit : Nat) : Output → List Event → Option Output
  | o, [] => some o
  | o, e :: es => do
    let next ← write limit o (if e.error then 2 else 1) e.bytes
    replay limit next es

def total (es : List Event) := (collect false es).length + (collect true es).length

theorem delivery (limit : Nat) (es : List Event) (o : Output)
    (initial : o.stdout.length + o.stderr.length ≤ limit) :
    replay limit o es =
      if o.stdout.length + o.stderr.length + total es ≤ limit then
        some ⟨o.stdout ++ collect false es, o.stderr ++ collect true es⟩
      else none := by
  induction es generalizing o with
  | nil => simp [replay, total, collect, initial]
  | cons e es ih =>
    obtain ⟨err, bytes⟩ := e
    by_cases fits : o.stdout.length + o.stderr.length + bytes.length ≤ limit
    · cases err <;> simp [replay, write, Nat.not_lt.mpr fits, collect, total]
      · rw [ih _ (by simp; omega)]
        simp [total]
        split <;> split <;> first | rfl | omega
      · rw [ih _ (by simp; omega)]
        simp [total]
        split <;> split <;> first | rfl | omega
    · cases err <;> simp [replay, write, Nat.lt_of_not_ge fits, collect, total] <;> omega

#print axioms delivery
end Streams
