-- SPDX-License-Identifier: Apache-2.0
-- Concatenated after Trace and Scheduler by check.py.
namespace Dispatch
open Scheduler

-- A turn begins in mode 3 or 4. A later call may record, return from
-- a compiled path, or run another interpreter segment.
inductive Tail : Nat → Nat → Nat → Prop where
  | finish (fuel) : Tail fuel fuel 0
  | interpreter {mode event fuel left final cost}
      (positive : 0 < fuel) (stop : suspended mode event fuel left)
      (next : Tail left final cost) :
      Tail fuel final (fuel-left+cost)
  | compiled {n head fuel left final cost rest}
      (nonempty : 0 < n) (run : Trace.Chunks n head fuel left cost)
      (next : Tail left final rest) :
      Tail fuel final (cost+rest)

theorem charges {fuel left spent : Nat} (segments : Tail fuel left spent) :
    Slice fuel left spent := by
  induction segments with
  | finish => exact .done _
  | interpreter positive stop _ ih =>
    exact .run _ _ _ _ ((handoff _ _ _ _ positive).mpr stop).1 ih
  | @compiled n head fuel left final cost rest nonempty run _ ih =>
    have balance := Trace.conserved nonempty run
    have exactCost : cost = fuel - left := by omega
    rw [exactCost]
    exact .run _ _ _ _ (by omega) ih

-- Connect actual suspension equations and trace chunk charges to the
-- process budget recurrence. No separate strict-progress assumption.
theorem turn {s t : Pool} {mode event budget first left spent rest final turns : Nat}
    (change : Step s t) (positive : 0 < quantum s.live budget)
    (normal : mode = 3 ∨ mode = 4)
    (stop : suspended mode event (quantum s.live budget) first)
    (segments : Tail first left spent)
    (next : Schedule t (budget - (quantum s.live budget - left)) final rest turns) :
    final + (quantum s.live budget - first + spent + rest) = budget ∧
    turns + 1 ≤ quantum s.live budget - first + spent + rest := by
  have progress := ((handoff _ _ _ _ positive).mpr stop).2.1
  exact shared (.dispatch s t budget first left spent rest final turns
    change (by omega) (charges segments) next)

#print axioms turn
end Dispatch
