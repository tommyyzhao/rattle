-- SPDX-License-Identifier: Apache-2.0
import Std
namespace Trace

-- Scalar fuel semantics for loops.mjs. A transfer to the interpreter
-- retries the instruction at j. A taken side exit consumes it.
inductive Exit where
  | retry (j : Nat)
  | branch (j : Nat)
  | backedge

def cost (n : Nat) : Exit → Nat
  | .retry j => j
  | .branch j => j + 1
  | .backedge => n

def valid (n : Nat) : Exit → Prop
  | .retry j | .branch j => j < n
  | .backedge => True

theorem charge (n fuel : Nat) (e : Exit) (hn : 0 < n)
    (ok : valid n e) (enter : n ≤ fuel) :
    cost n e ≤ fuel ∧ (fuel - cost n e = fuel ↔ e = .retry 0) := by
  cases e <;> simp [valid, cost] at * <;> omega

-- A complete turn recurs, a side exit returns. Only enter a turn if
-- the whole path fits. The last parameter counts guest instructions.
inductive Run (n : Nat) : Nat → Nat → Nat → Prop where
  | stop (fuel) (short : fuel < n) : Run n fuel fuel 0
  | leave (fuel e) (enter : n ≤ fuel) (ok : valid n e) (side : e ≠ .backedge) :
      Run n fuel (fuel - cost n e) (cost n e)
  | turn (fuel left spent) (enter : n ≤ fuel) (next : Run n (fuel-n) left spent) :
      Run n fuel left (n+spent)

theorem balance {n fuel left spent : Nat} (hn : 0 < n)
    (run : Run n fuel left spent) : left + spent = fuel := by
  induction run with
  | stop => simp
  | leave fuel e enter ok _ => exact Nat.sub_add_cancel (charge n fuel e hn ok enter).1
  | turn fuel left spent enter _ ih => omega

-- The JS wrapper lends a chunk to Wasm and subtracts only its consumption.
-- Continuing requires both a zero remainder and a return to the head.
inductive Chunks (n head : Nat) : Nat → Nat → Nat → Prop where
  | last (fuel left spent) (small : fuel ≤ n*1024) (run : Run n fuel left spent) :
      Chunks n head fuel left spent
  | exit (fuel remFuel spent pc) (big : n*1024 < fuel)
      (run : Run n (n*1024) remFuel spent) (out : remFuel ≠ 0 ∨ pc ≠ head) :
      Chunks n head fuel (fuel - (n*1024-remFuel)) spent
  | more (fuel left spent rest) (big : n*1024 < fuel)
      (run : Run n (n*1024) 0 spent)
      (next : Chunks n head (fuel - n*1024) left rest) :
      Chunks n head fuel left (spent+rest)

theorem conserved {n head fuel left spent : Nat} (hn : 0 < n)
    (runs : Chunks n head fuel left spent) : left + spent = fuel := by
  induction runs with
  | last _ _ _ _ run => exact balance hn run
  | exit _ _ _ _ _ run _ => have h := balance hn run; omega
  | more _ _ _ _ _ run _ ih => have h := balance hn run; omega

theorem progress (n fuel : Nat) (hn : 0 < n) (enter : n ≤ fuel) :
    fuel - n < fuel ∧ fuel - n*1024 < fuel := by omega

-- Model the subtraction performed by i64.sub inside the trace. Under
-- the entry guard this is exact even across the signed i64 boundary.
theorem exact_sub (n : Nat) (fuel : BitVec 64) (e : Exit) (hn : 0 < n)
    (ok : valid n e) (enter : n ≤ fuel.toNat) :
    (fuel - BitVec.ofNat 64 (cost n e)).toNat + cost n e = fuel.toNat := by
  have bound := (charge n fuel.toNat e hn ok enter).1
  have lt := fuel.isLt
  rw [BitVec.toNat_sub, BitVec.toNat_ofNat, Nat.mod_eq_of_lt (show cost n e < 2^64 by omega)]
  have eq : 2^64 - cost n e + fuel.toNat = fuel.toNat - cost n e + 2^64 := by omega
  rw [eq, Nat.add_mod_right, Nat.mod_eq_of_lt (by omega)]
  omega

theorem accounting :
    (∀ n head fuel left spent, 0 < n → Chunks n head fuel left spent → left + spent = fuel) ∧
    (∀ n (fuel : BitVec 64) e, 0 < n → valid n e → n ≤ fuel.toNat →
      (fuel - BitVec.ofNat 64 (cost n e)).toNat + cost n e = fuel.toNat) :=
  ⟨fun _ _ _ _ _ => conserved, exact_sub⟩

#print axioms accounting
end Trace
