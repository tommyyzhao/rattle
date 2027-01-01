-- SPDX-License-Identifier: Apache-2.0
-- Big-step judgments on raw instruction fragments. Stack top comes first.
namespace RegisterStack
open Frame (Word Bank enter commit)
open Registers
abbrev Bytes := List Nat
abbrev Stack := List Word

-- A valid expression leaves one i64. Require valid instructions even on
-- the unselected side of an if. All indices here fit in one ULEB byte.
inductive Typed : Bytes → Prop where
  | zero : Typed [66,0]
  | get (k : Nat) (bound : k < 32) : Typed [32,k]
  | bin {x y : Bytes} {op : Nat} (a : Typed x) (b : Typed y)
      (code : op ∈ [124,125,126,127,128,131,132,133]) : Typed (x ++ y ++ [op])
  | branch {t p x y : Bytes} (test : Typed t) (pred : p = [80] ∨ p = [66,127,81])
      (a : Typed x) (b : Typed y) : Typed (t ++ p ++ [4,126] ++ x ++ [5] ++ y ++ [11])

-- Raw i64.eqz or i64.const -1 followed by i64.eq, consumed by the if.
inductive Test : Bytes → Word → Bool → Prop where
  | eqz (x : Word) : Test [80] x (decide (x = 0))
  | neg (x : Word) : Test [66,127,81] x (decide (x = -1))

inductive Push (ls : Bank) : Bytes → Stack → Stack → Prop where
  | zero (s : Stack) : Push ls [66,0] s (0::s)
  | get (s : Stack) (k : Nat) (bound : k < 32) : Push ls [32,k] s (ls k::s)
  | bin {x y : Bytes} {a b v : Word} {op : Nat} {s : Stack}
      (lhs : Push ls x s (a::s)) (rhs : Push ls y (a::s) (b::a::s))
      (result : binary op a b = some v) : Push ls (x ++ y ++ [op]) s (v::s)
  | branch {t p x y : Bytes} {a v : Word} {s : Stack} {take : Bool}
      (test : Push ls t s (a::s)) (pred : Test p a take)
      (yes : Typed x) (no : Typed y)
      (taken : Push ls (if take then x else y) s (v::s)) :
      Push ls (t ++ p ++ [4,126] ++ x ++ [5] ++ y ++ [11]) s (v::s)

def legal : Expr → Prop
  | .zero => True
  | .get k => k < 32
  | .binary op x y => legal x ∧ legal y ∧ op ∈ [124,125,126,127,128,131,132,133]
  | .branch _ t x y => legal t ∧ legal x ∧ legal y

theorem typed (e : Expr) (h : legal e) : Typed (bytes e) := by
  induction e with
  | zero => exact .zero
  | get k => exact .get k h
  | binary op x y ih jh => exact .bin (ih h.1) (jh h.2.1) h.2.2
  | branch neg t x y th ih jh =>
    exact .branch (th h.1) (by cases neg <;> simp) (ih h.2.1) (jh h.2.2)

theorem push (ls : Bank) (e : Expr) (v : Word) (s : Stack)
    (h : legal e) (ok : eval ls e = some v) : Push ls (bytes e) s (v::s) := by
  induction e generalizing v s with
  | zero => cases Option.some.inj ok; exact .zero s
  | get k => cases Option.some.inj ok; exact .get s k h
  | binary op x y ih jh =>
    simp only [eval,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨a,ha,b,hb,result⟩ := ok
    exact .bin (ih a s h.1 ha) (jh b (a::s) h.2.1 hb) result
  | branch neg t x y th ih jh =>
    simp only [eval,bind,Option.bind_eq_some_iff] at ok
    obtain ⟨a,ha,result⟩ := ok
    have pred : Test (if neg then [66,127,81] else [80]) a
        (decide (a = if neg then -1 else 0)) := by
      cases neg
      · exact .eqz a
      · exact .neg a
    apply Push.branch (th a s h.1 ha) pred (typed x h.2.1) (typed y h.2.2)
    simp only [decide_eq_true_eq]
    by_cases he : a = (if neg then -1 else 0)
    · rw [ite_eq_left he] at result ⊢
      exact ih v s h.2.1 result
    · rw [ite_eq_right he] at result ⊢
      exact jh v s h.2.2 result

-- The local.set pops the expression result and preserves the stack tail.
inductive Runs : Bytes → Bank → Stack → Bank → Stack → Prop where
  | nil (ls : Bank) (s : Stack) : Runs [] ls s ls s
  | store {ls final : Bank} {s out : Stack} {body more : Bytes} {v : Word} {k : Nat}
      (bound : 0 < k ∧ k < 32) (value : Push ls body s (v::s))
      (rest : Runs more (fun j => if j = k then v else ls j) s final out) :
      Runs (body ++ [33,k] ++ more) ls s final out

theorem reg (k : Nat) (hk : k < 32) : legal (readReg k) := by
  unfold readReg
  split
  · trivial
  · change k+1 < 32
    omega

theorem body (xs : List Inst) (mem : Bank) (fuel : Word) (s : Stack)
    (hv : ∀ i ∈ xs, valid i) :
    Runs (xs.flatMap (fun i => encode (emit i))) (enter mem fuel) s
      (enter (xs.foldl step mem) fuel) s := by
  induction xs generalizing mem with
  | nil => exact .nil _ _
  | cons i xs ih =>
    obtain ⟨hd,hn,hm,hc⟩ := hv i (by simp)
    have next := ih (step mem i) (fun j hj => hv j (by simp [hj]))
    have eq := one i mem fuel
    rw [List.flatMap_cons,List.foldl_cons]
    by_cases hd' : i.d = 31
    · simp only [emit,hd',↓reduceIte,execute] at eq
      rw [← Option.some.inj eq] at next
      simpa [emit,hd',encode] using next
    have ok := safe i.op _ _ _ _ _ _ _ (Registers.read mem fuel i.n)
      (Registers.read mem fuel i.m) (Registers.read mem fuel i.acc)
    have law : legal (lower i.op (readReg i.n) (readReg i.m) (readReg i.acc)) := by
      cases i.op <;> simp [lower,legal,reg i.n hn,reg i.m hm,reg i.acc hc]
    simp only [emit,hd',↓reduceIte,execute,ok] at eq
    rw [← Option.some.inj eq] at next
    simp only [emit,hd',↓reduceIte,encode]
    exact .store (by omega) (push _ _ _ s law ok) next

def check (words code : List Nat) : Bool :=
  match words.mapM decode with
  | none => false
  | some xs => xs.flatMap (fun i => encode (emit i)) == code

theorem sound (words code : List Nat) (mem : Bank) (fuel : Word) (s : Stack)
    (accepted : check words code = true) :
    ∃ xs final, words.mapM decode = some xs ∧
      Runs code (enter mem fuel) s final s ∧ final 0 = fuel ∧
      commit mem final = xs.foldl step mem := by
  unfold check at accepted
  cases ok : words.mapM decode with
  | none => simp [ok] at accepted
  | some xs =>
    simp only [ok,beq_iff_eq] at accepted
    subst code
    refine ⟨xs,enter (xs.foldl step mem) fuel,rfl,body xs mem fuel s (fields words xs ok),rfl,?_⟩
    have eq := decoded words xs mem fuel ok
    rw [sequence,Option.map_some] at eq
    exact Option.some.inj eq

example : check sampleWords sampleBytes = true := by decide +kernel
#print axioms typed
#print axioms push
#print axioms body
#print axioms sound
end RegisterStack
