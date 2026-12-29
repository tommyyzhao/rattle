# Concurrency and progress

## Linux x86-64

For an executable covered by a verdict, [the Linux refinement claim](../rattle/docs/WHAT-IS-PROVED.md)
relates machine runs to MIR runs under the documented machine, environment and toolchain assumptions.
For a total `main`, the termination claim requires a fair run that is never killed.
On an unfair or killed run, only the safety part of that comparison applies.
An unchecked build has no such verdict.

[Fairness](../x86-model/x86-user/docs/CLAIM.md#fairness) includes eventual execution of owed steps,
completion of wakes, eventual visibility of stores and replies owed by the environment. A thread
waiting for the application to release a lock can still wait indefinitely. A scheduling policy
that lets another worker monopolize a processor can invalidate the fairness premise.
There is no deadline bound. Running out of resources can count as an end even when no useful
work completed.

The [backend model](../rattle/compiler/backend/refinement/DETAILS.md) includes store buffers.
Do not assume that every access across threads takes effect in one global source order.
The claim excludes executions outside the model and does not extend to another instruction set.

## macOS arm64

Treat the native executable as tested code. A MIR proof, when present, stops before the native
code generator. This port makes no machine-level totality, scheduling fairness or weak-memory
refinement claim. In a spinning handoff we assume both workers keep getting CPU time, their
stores become visible and neither exits while the other is waiting. A stalled run alone cannot
distinguish starvation, a delayed store, a lost wake or a protocol bug.

## Atomic operations on both targets

Rattle's CPU [atomic API](../rattle/library/core/src/sync/atomic.rt) specifies acquire reads and
release writes even for `Relaxed`. [Loads and stores](../rattle/library/core/src/sync/atomic/plain.rt)
select distinct intrinsics for `SeqCst`. Only a `SeqCst` fence has an effect in this API.
That describes the source semantics. Do not transfer these assumptions to plain accesses,
foreign code or GPU atomics. The arm64 tests cover specific emitted instructions and executions.
They cannot exclude every weak-memory outcome, prove fairness or certify all atomic operations.

## One reusable slot

The [message test](atomic/demo/main.rt) separates two obligations for each sequence number.

1. The producer writes the payload and publishes the sequence with a release store. The
   consumer waits for that sequence with an acquire load before checking the payload.
2. After its last read, the consumer releases an acknowledgement for that sequence. The
   producer acquires the matching acknowledgement before overwriting the slot.

Without the second step a consumer can observe the first sequence, pause, then read the next
payload. Stronger ordering of the first publication alone cannot prevent that overwrite.
The test runs 10,000 handoffs with distinct 64-bit sequences, then 10,000 with 8-bit
sequences and acknowledgements. The latter wrap 39 times and end at 16. Each payload
still identifies the full iteration, so a stale value from an earlier cycle fails the check.
Only one message can be outstanding. This test gives no assurance for protocols with
multiple outstanding messages, cancellation or early worker exit. A service needs a
policy for those cases and its own time budget.

On Apple Silicon, from this directory with the native tree prepared, run
`RATTLE="$PWD/build/rattle-a64" python3 test-atomic.py`.
The [test runner](test-atomic.py) checks the helper's release stores and acquire loads at
8, 16, 32 and 64 bits in three generated layouts. It also checks neighboring slots and both
message exchanges. The instruction check is local to [the helper](atomic/helper/lib.rt).
It does not inspect every instruction of the threaded exchange or exercise Linux x86-64.

## Strong compare and exchange

Run `python3 test-compare-exchange.py --rustc rustc` in the same directory on
Apple Silicon. Omit `--rustc rustc` to run just the Rattle checks. The
[test](test-compare-exchange.py) uses the same source and independently
computed output for Rust and three Rattle builds (baseline, optimized and
optimized with the proved generator). All three Rattle builds skip program proofs.

For each unsigned width from 8 through 64 bits, the test pairs all five
success orderings with each of Relaxed, Acquire and SeqCst on failure.
It checks a top-bit mismatch, a successful replacement, a successful
same-value write and a reset. Each check includes the returned variant,
the full old value, the new value and both adjacent words. Separate compiler
invocations must reject Release and AcqRel as literal failure orderings.

The calls run in one thread. They test value semantics and diagnostics.
They cannot establish atomicity under contention, visibility between threads,
progress or any particular hardware instruction sequence.
