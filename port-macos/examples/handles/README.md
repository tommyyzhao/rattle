# A ledger for one reusable resource

Run `python3 test-handles.py` from `port-macos` with a native compiler in
`build/rattle-a64`. The test runs [the example](main.rt) with the baseline
and optimized generators. Both builds check linear use and run assertions.
Neither build checks an AnTT proof.

[The ledger](ledger.rt) gives each share of a resource a linear `Handle`.
It implements neither `Copy` nor `Drop`. A caller can keep a copyable
`Receipt` to ask whether that share is still live. A receipt cannot
authorize an operation.

The example uses slot 7, owner 1 and then owner 2. Each row shows the state
after the operation. An entry in the ticket list names its current owner.

| Operation | Generation | Live tickets | Count |
| --- | --- | --- | ---: |
| Open the slot for owner 1 | 1 | 0 → 1 | 1 |
| Retain the first share | 1 | 0 → 1, 1 → 1 | 2 |
| Transfer the first share to owner 2 | 1 | 1 → 1, 2 → 2 | 2 |
| Release the retained share | 1 | 2 → 2 | 1 |
| Try to retain after all three tickets have been issued | 1 | 2 → 2 | 1 |
| Release the transferred share | 1 | none | 0 |
| Reopen for owner 1 | 2 | 0 → 1 | 1 |

The count comes from the occupied ticket entries. A successful retain adds
one entry. Transfer spends one ticket and issues another, preserving the
count and every other share. A failed transfer or release returns the
original handle in `Err`, so the caller can recover without losing it.

Two different checks prevent replay. A spent ticket stays spent until the
slot reopens. Reopening advances the generation, so the old receipt fails
even when the ticket and owner match again. Generation 255 is the last one.
Retain, transfer and release still work in that generation. The next open
fails instead of wrapping. The three-ticket limit is per
generation, including transfers, to make exhaustion easy to test.

Slot 8 keeps its first share live while slot 7 cycles through all 255
generations. Each time slot 7 reopens, the example checks that both the
first receipt and the immediately preceding receipt are stale. Slot 8 can
still release and reopen for the same owner after slot 7 is exhausted.
It then retains a share after the original handle is released. In the
next generation it transfers the first handle and retains the new one.
Both operations exercise the rights of a nonzero ticket while the slot
still has capacity.

This is a single-threaded, in-memory example. Owner zero is reserved.
The caller must assign unique slot IDs and must never restart a generation
counter under an ID whose handles or receipts may still exist. A persistent
system would need to store this identity and generation across restarts.

## Transfer a reservation without refunding it

[The reservation example](../reservations.rt) combines this ledger with
the [two single-use budget tickets](../budget/README.md). Run it with the
same `python3 test-handles.py` command above. The example deliberately
allows one outstanding reservation per account. Its budget ticket identifies
the amount held. Its ledger tracks who may settle it.

The account module keeps the underlying handles private. A linear `Permit`
can transfer or settle the reservation. A linear `Observer` can obtain an
audit receipt and must eventually be closed. The compiler rejects using
an observer as a permit, settling twice or reusing a transferred permit.
Passing a permit to the wrong account instead fails at runtime and returns
the original permit. The example checks this with two accounts whose
generation, ticket and owner match.

The first account starts at capacity M = 2⁶⁴ − 1.

| Operation | Free | Held | Spent | Live shares |
| --- | ---: | ---: | ---: | --- |
| Reserve M on budget ticket 0 and retain an observer | 0 | M | 0 | Permit and observer |
| Transfer to owner 2 | 0 | M | 0 | New permit and observer |
| Try a fourth share ticket in this generation | 0 | M | 0 | Same permit and observer |
| Cancel and attempt to reserve while the observer remains | M | 0 | 0 | Observer |
| Close the observer and reserve one on budget ticket 1 | M − 1 | 1 | 0 | Fresh permit |
| Commit the fresh permit | M − 1 | 0 | 1 | None |

Cancellation restores funds and permanently consumes budget ticket 0.
Closing the last observer allows a fresh generation.

### Commit with two observers

The next two runs each reserve M − 1 and retain two observers. A transfer
would need a fourth share ticket, so the caller gets its permit back and
uses it to commit. One unit is free. The account still refuses to reserve
that unit until **both** observers close. The runs close the observers in
opposite orders. Each also checks that a different account with the same
owner, generation and ticket numbers refuses to act on these handles.

The final unit opens generation 2. After issuing tickets 0, 1 and 2 to
the same owner again, the example checks all three old receipts. None
may become live again. Closing both new observers leaves just the permit,
but all three tickets have been issued, so retaining another share still
fails. Committing the permit brings total spending to M in both runs.

Each successful open consumes one of the two budget tickets. This bounds
the number of generations per account. The example checks linear use and
runtime assertions. It has no AnTT proof of conservation, crash recovery
or concurrency guarantees.
