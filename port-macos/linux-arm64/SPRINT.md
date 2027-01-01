# ARM64 sprint wrap-up (2027-01-01)

## Landed on `arm64-fast`

- Linux ARM64 build, optimizing compiler, 139 compiler shims with AnTT
  dispatch proofs, startup proof through stack setup and relocation-table
  setup. Scope and limits: [NATIVE.md](NATIVE.md).
- Blood comparisons: committed `bench-*.json*` files here. They cover the
  listed workloads only.
- Wasm port and proofs: [../wasm/formal/README.md](../wasm/formal/README.md).
- Fork PRs #1 to #5 (build time and disk): merged.

## Open

1. Relocation-loop lemmas in `verify-shims.py` (`relocation_model`,
   `relocation_loop`) were checked on their own. Nothing calls them yet.
   Next step: link them into the entry theorem.
2. Runtime beyond that point, kernel behavior and optimized-code
   correctness are unproved.
3. Wasm: the `wrapping_sub`/`wrapping_mul` fast paths are proved. Suggested
   next: baseline prologue and epilogue for `wordmath::difference`.
4. Blood parity on larger applications is unmeasured.

## Research not yet acted on

Reports are static reads or authors' claims. Re-check before porting.

- Fork survey: run the closure and lifetime repro programs from
  `bmarti44/rattled` (`e0351a3555`, `86258e5ac1`, `0a030a8b04`, `bc4baa06ad`);
  content-keyed proof cache; cap `prove.py` jobs and threads by memory;
  axiom listing behind `pub use`.
- Low-level review: O3 worker tables never freed, no `MAP_NORESERVE`, thread
  count ignores RAM, identical code folding, per-function validation of
  `fold`/`fuse`.
- Hot loops (fish, nbody, horse, fib, matmul): seven measured hand-patch
  fixes. Whether any landed was not checked.
- Compile time: reuse std `-O3` objects, decode only reached bodies.
  Precompiled std is already in `../compile.sh`.

Raw reports:
`~/Projects/private-archives/opensource/rattle/evidence/perf-gap-20261224/`.

## Already done, despite what a report says

- The survey's "port upstream AnTT soundness fixes" landed earlier in
  `bd78a995c`. "open (listed). Backport on arm64-fast" in the soundness record
  means the backport exists. Check `git log --grep=<upstream hash>` first.
- Stale vector mask facts: fixed in `cf3bb8c83`.
- FlagM and LSE on older phones: Linux code uses neither (NATIVE.md).

## Operating notes

- The full `verify-shims.py --test` run exceeds 2300 s on one phone core.
  Run the optimized image's proof and the controls as separate jobs.
