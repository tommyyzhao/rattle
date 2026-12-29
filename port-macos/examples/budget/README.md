# Accounting for a fixed budget

The [Build example](budget.rt) has two single-use reservation IDs, 0 and 1.
Each starts empty. A positive reservation moves units from free to held.
Committing spends the full reservation. Releasing returns it to free.
Neither action makes that ID available again. A refusal must preserve all
balances and both tickets.

The intended invariant is that free, held and spent sum to the initial
capacity in mathematical integers. Held and spent must also equal the
amounts on the corresponding tickets. This second check matters at the
u64 boundary. After reserving 1 from a capacity of 18446744073709551615,
reserving the entire capacity again must fail. Adding the request to the
held balance before testing it could wrap to zero.

Run `python3 test-budget.py` from `port-macos` with the native compiler
in `build/rattle-a64` and Rust on the path. A Python model recomputes the
balances from the tickets after each operation. The test compares every
snapshot with Rust and both native Rattle generators. The Rust build omits
Rattle's Drop derive and the I/O attribute. This synthetic example has no
AnTT proof and does not meter actual compiler resource use.

The native run adds six histories (24 operations) to the replay corpus below.
For each ticket, an invalid ID with bit 63 set has the same low 32 bits as
the valid ID. A reservation, commit or release with that ID must fail without
changing either ticket. The valid operations must retain the full amount
of 2³² + 1. Two short histories also check that a request for 2⁶³ + 1 units
against a capacity of one leaves the ticket available for a valid request.

## Independent replay

Run `python3 test-budget.py --emit-corpus DIR` with a new directory name.
The generator checks both file hashes before writing. Each line of
`histories.txt` starts a new build with the given capacity, followed by
commands `R id amount`, `C id` or `X id` for reserve, commit and release.
The [batch adapter](main.rt) expects well-formed UTF-8 input. It processes
one history at a time, reusing its buffer. It accepts LF, CRLF and a final
line without a newline. The longest line determines input buffer size, with
no byte cap. A later input error can leave earlier results on stdout. Each operation
produces a line of `snapshots.txt` in the following order.

```text
accepted free held spent state0 amount0 state1 amount1
```

Accepted is 1 for success and 0 for refusal. States 0, 1, 2 and 3 denote
empty, held, committed and released. Empty and released tickets report
amount zero. Integers are decimal.

The first 5,088 histories cover every outgoing transition of the reachable
states for capacities 0 through 4, then u64 maximum minus one and maximum.
For small capacities, amounts range from zero to capacity plus one. For
the last two capacities, the amounts are 0, 1, 2 and those two capacities.
All include invalid ID 2. Another 10,000 seeded histories exercise longer
sequences and interior values. The 15,088 histories produce 138,408 snapshots.
