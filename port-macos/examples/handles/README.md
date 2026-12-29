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
