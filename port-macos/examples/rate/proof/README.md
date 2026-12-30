# Arithmetic of the streaming rate guard

Run `antt check --no-cache src` in this directory. The proof models the
arithmetic in [guard.rt](../guard.rt) with native natural numbers.

* `digit` and `value` cover the wrapping byte subtraction and digit range.
* `overflow` shows that the decimal cutoff rejects exactly the steps
  whose mathematical result would exceed the largest u64.
* `safe` bounds both products and the sum in the quotient/remainder
  calculation for a valid limit and a u64 denominator.
* `agrees` and `decision` compare the result to the widened multiplication
  used in [reference.rs](../reference.rs), including the invalid-input code.

These are proofs of the arithmetic expressions. The read loop, state
transitions, UTF-8 handling and generated machine code are outside the
model. [test-rate.py](../../../test-rate.py) exercises those separately.
