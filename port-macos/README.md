# Rattle on macOS

A native arm64 Rattle compiler for macOS, whose programs are native arm64 executables. This is an unofficial port of [anthropics/rattle](https://github.com/anthropics/rattle), from its commit `3237c149`.

**These build commands do not prove the resulting executable.** The
[ARM64 model and proofs](../rattle/compiler/backend/arm64/README.md)
cover parts of the native backend. The LLVM path has separate [limits](#limits).

For a Linux ARM64 worker, see the [Linux bootstrap kit](linux-arm64/README.md).

## LLVM build

```sh
./build.sh                           # makes dist/
```

```sh
dist/bin/rattlec hello.rt            # writes ./hello
dist/bin/rattlec --run hello.rt      # compiles it and runs it
dist/bin/rattle                      # the whole compiler, with the prover
```

`rattlec` needs Xcode's command line tools, for `clang`. The build also needs `rustup`, which fetches the nightly that AnTT names.

## The native compiler, with no LLVM

This fork joins [rattle-foundation/rattle](https://github.com/rattle-foundation/rattle) with [roscopeco/rattle](https://github.com/roscopeco/rattle)'s arm64 port, and works on what `-O3` makes for arm64. It isn't affiliated with either.

Run the commands below from `port-macos`. Start with an older native
ARM64 Rattle compiler and keep its adjacent AnTT library if required.
`from-seed.sh` compares the compiler executables from stages two and
three, then installs a checked compiler and library pair in `build/`.
The alternative bootstrap path uses the LLVM build above and
`./build-arm64.sh` with `antt` on `PATH`. This compiles directly from
`build/arm64/rattle`. If you supply `RATTLE` from another checkout,
it must accept the target declarations used by the current compiler crates.

When updating an existing checkout after ARM64 overrides are added or
removed, run `python3 ../rattle/compiler/backend/arm64/layer.py --for-compiler`
from `port-macos` before compiling. This updates the links that select
the library sources. Cache validation uses the already selected files.

```sh
./from-seed.sh OLDER_RATTLE          # three stages; the last two have to be the same bytes
./compile.sh hello.rt                # ./hello, at -O3; the first run also compiles the standard library
./compile.sh --proved hello.rt       # baseline generator, still skips program proofs
./check-o3.py                        # each test program, both ways: output and exit code have to agree
./edges.py                           # what -O3 rewrites for arm64, at the edges of its types, against rustc
./fuzz.py 200 5000                   # random loops, against rustc without its optimizer
```

If a child in `edges.py` fails to produce a comparable result, the runner exits
nonzero and writes a JSON object with schema `rattle.edge-run-failure.v1` to stderr.
Use `program`, `case` (zero-based), `runtime` and `kind` to identify the failure.
Kinds are `wall_timeout`, `host_error`, `signal`, `nonzero_exit` and
`unexpected_stderr` (exit zero with diagnostic output). Recognized panics still
participate in the Rust comparison.

`returncode` uses Python's negative signal convention. It is null for a runner
timeout or host error. Only signal deaths set `signal` to a positive number.
SIGKILL alone cannot identify memory exhaustion. `elapsed_ns` measures host
wall time for this attempt, including launch and result processing.
`wall_limit_seconds` is the subprocess timeout. `stderr_head_hex` encodes up to
240 observed bytes, with `stderr_truncated` indicating more. Treat `detail` as
optional human-readable context. Build failures and comparison mismatches keep
their own diagnostics. This record gives no proof status, CPU time or peak RSS.

| File | What it does |
|---|---|
| `from-seed.sh` | Builds this tree's compiler from an older native one. The seed only makes stage 1. |
| `build-antt.py` | Builds the AnTT dylib with Cargo's locked dependencies and prints the artifact path. |
| `native.py` | Builds a crate of `seed/crates.txt` and those below it. `-O3` takes the optimizing generator. |
| `compile.sh` | Compiles one program. It keeps the compiled standard library in `build/std`. |
| `crates.sh` | Writes `seed/crates.txt` anew, after a change to the BUILD files. |

After copying AnTT, `build-native.sh` and each stage of `from-seed.sh`
run `check-native-pair.py`. The latter build also checks the final copy in
`build/`. On Apple Silicon this requires Apple's `dyld_info` and a compiler
that allows dyld to report loaded images. The check compares the installed
dylib with the Cargo artifact, checks that it exports the compiler's AnTT
imports, then runs `--version` without inherited dyld overrides. It fails
if the loader does not confirm the adjacent image or either file changes
between hashes. Run `python3 test-native-pair.py` for the Mach-O fixtures.
Matching symbol names and successful startup leave calling conventions,
checker behavior and independent build reproducibility to separate tests.

For the final installation in `build/`, `from-seed.sh` checks a staged pair
before replacing either file. It keeps hard links to any previous pair
until the installed pair passes the same checks. An ordinary failure during
replacement or validation rolls back both files. If recovery itself fails,
inspect the directory named in the error for backups. Run the build with
exclusive access to its output directory. The two renames are separate
operations and cannot protect concurrent readers or survive every crash.

Both `from-seed.sh` and `build-arm64.sh` check that every logic library
the compiler embeds has readable AnTT sources. If you prepare the tree
yourself for a compiler build with `native.py`, first run
`python3 ../rattle/compiler/backend/arm64/layer.py --for-compiler`
from this directory. This regenerates the embedded launcher with the current
call table even if source timestamps were restored. It writes each of
`build/launcher.hex` and `build/logic-hashes.rt` to a temporary file and
installs changed bytes by atomic rename. The two files are updated
separately. Finish preparation before starting a build. Without that flag a
partial tree is allowed for building applications with an existing compiler.

The native compiler in `build/rattle-a64` builds and links arm64 Mach-O
executables. These two steps default to `aarch64-macos` and reject other
targets before compiling or opening objects. The front end still understands
all three names in `--print target-list`. Its first entry and `--print cfg`
describe the default for `build`. Other steps retain their existing defaults.
Run `python3 test-macos-target.py` with the arm64 source tree prepared to
check the reported target, file headers, execution and refusal paths.

What to know before you use it:

- **No proof covers the code that `-O3` makes for arm64**, nor a compiler that is built with it. `check-o3.py`, `edges.py` and the self-build test it.
- In `compile.sh`, the historical flag `--proved` selects `--baseline`.
  Both paths invoke `build --unproved`. The native backend has a trusted A64
  model and proofs for individual functions under layout assumptions.
  [Open obligations](../rattle/compiler/backend/arm64/README.md#what-isnt)
  include loading the image, starting the runtime and proving process behavior.
- `std::process::Command` is absent on macOS.
- `object` takes the optimizing generator only with `--unproved`.
- [Concurrency and progress](CONCURRENCY.md) explains the scheduling and memory-ordering assumptions for Linux x86-64 and macOS arm64.

## How it works

1. `rattle bodies`, the compiler's own front end, takes source to MIR. It is the real compiler, with no change to its source.
2. `rattle-arm64` reads that MIR with the standard library's, and writes LLVM IR. It copies each generic function for each list of arguments, so it needs none of the tables that Rattle's x86 code builds at run time. A `dyn`'s hidden types are found by comparing its table with each that the program has.
3. `clang` optimizes that and links it with `runtime.c`, which starts the program and its threads, and answers Linux's system calls by macOS's.

| File | What it has |
|---|---|
| `rattle-arm64/src/mir.rs`, `file.rs` | MIR, and the `.bodies` files that hold it |
| `rattle-arm64/src/types.rs` | Concrete types, witnesses and layouts, from the rules in `logic/semantics/language/src/Layout` |
| `rattle-arm64/src/arith.rs`, `body.rs`, `emit.rs` | Operators, function bodies, and the program around them |
| `rattle-arm64/src/runtime.c` | What a program needs from macOS |
| `antt-link/` | AnTT and its facade, as a static library that the compiler links |

## Building

`build.sh` makes `dist/` from `seed/mir`, the MIR of the compiler. If that is missing, `fetch-seed.sh` downloads it from this fork's releases and checks its SHA-256. Then it has the new compiler compile its own source, and compares.

The seed came from the x86-64 bootstrap, which takes hours in Docker: `stage1.sh` (native, in an arm64 container), `stage3.sh` and `bodies.sh` (under Rosetta). Once there is a native compiler, `self.py` writes the same files in seconds. `seed/generated` has the three sources that Rattle's own build computes with AnTT. After a change to the compiler's source it needs making again, as `generate_sources` in `rattle/bootstrap/steps.sh` does.

## Checking theorem resource reports

Keep the compiler paired with the `libantt_link.dylib` built from the same
sources. The compiler imports versioned run-limit and tactic-ceiling accessors. A mismatched
older library can pass the link step and fail when macOS starts the executable.
Keep a bootstrap compiler and its own library together in a separate folder.
Build the new library first with `python3 build-antt.py`, use it for
`native.py --image` and copy it beside the new compiler as shown below.

Run `python3 test-theorem-resources.py build/pin` in this directory with the
compiler layer prepared. It checks the core prerequisites and the same
identity theorem under default and restricted budgets. It also checks an
`omega` call under its own ceiling, an ordinary refusal and stale-output
cleanup. It blocks each report path in turn and checks that the original
refusal and the other report survive. With 101 errors it checks that both
reports count even the error omitted from the display.
Use `--tactic-json` on the theorem step for the reported ceiling
and `--resource-json` for direct run limits. Neither flag changes a proof
budget. See the [proof driver format](../stack/cargo-rattle/PROVE-JSON.md#the-last-line)
for the scope of these observations.

## Comparing native standard-library contracts

For a compiler build, `native.py` passes nonempty `RATTLE_VERSION` and
`RATTLE_COMMIT` to the compiler's own `cli` crate. Both enter its cache
keys. Set them explicitly from a clean checkout and record their values.
Without them the corresponding fields in `--version` remain unknown.
`test-native-options.py` uses a small substitute for the compiler's
`cli` and `rattle` crates to check that changing either input updates
the executable and clearing both restores the original bytes. This
exercises warm cache invalidation. Clean compiler builds are still needed.

Use two separate clean checkouts of one commit with the same seed,
target, Rust toolchain and worker count. Keep the seed and its own
library together in a separate directory and point `RATTLE` at the seed.
Use an empty Cargo output directory per checkout. The driver asks Cargo
for the current artifact even when an older library is present. A warm
Cargo build still uses its cache and cannot establish reproducibility.
The dylib build uses the nightly pinned in `antt-link/rust-toolchain.toml`
with `-Ztrim-paths` and `profile.release.trim-paths="all"` so that Rust
source locations use package paths instead of the absolute checkout path.
Keep the checked-in `antt-link/antt` symlink to the repository's AnTT tree.
This gives the facade workspace-relative dependency paths while AnTT keeps
its own workspace settings. With paths outside the workspace Cargo can
assign different crate identifiers in different checkouts, even with
source location trimming.
The driver sets `SOURCE_DATE_EPOCH=0` for Cargo and its children. This
fixes the C date and time in mimalloc's version string at the Unix epoch.
Use a fresh target directory after upgrading the driver. Cargo can reuse
an older mimalloc archive when only the environment changes.
Record `rustc -vV` and `cargo -V` from `antt-link`, the SDK and linker,
the checkout path, the seed and library hashes and any build overrides.
In each prepared arm64 tree run the following from `port-macos` with
Python 3.11 or later.

```sh
export RATTLE_VERSION=contract-check-v1 RATTLE_COMMIT="$(git rev-parse HEAD)"
export TARGET=aarch64-macos RATTLE_JOBS=2 CARGO_BUILD_JOBS=2
export CARGO_TARGET_DIR="$PWD/build/pin-antt"
library=$(python3 build-antt.py) || exit 1
python3 native.py build/pin rattle --image "$library" -O3
cp "$library" build/pin/
DYLD_PRINT_LIBRARIES=1 build/pin/rattle --version 2>build/pin-images.log
dwarfdump --uuid build/pin/libantt_link.dylib
python3 stdlib-contracts.py build/pin build/contracts
```

Check the loaded library path and UUID in each log against the local
copy. The UUID helps identify the image and does not replace a byte
comparison. Compare both executables and checker libraries with `cmp`, then compare
the two contracts directories with `diff -ru`. Keep the manifests and raw
JSONL. Require a named review of each changed crate on upgrade. A fresh
output directory prevents partial reruns from mixing old and new streams.
The v2 manifest adds `sources_sha256`, one digest per library crate. The
exporter walks the layered `src` directories for `.rt` and `.rs` files.
Each digest covers sorted source paths relative to the crate's `src`, the
file link chain and the SHA-256 of the bytes read. Absolute layer links
are relative to the checkout in the digest. Relative links keep their
spelling. Moving the checkout preserves the digest. Replacing a link
with a copy or redirecting it to an identical file requires review.
The inventory includes inactive source files and excludes files outside
these directories unless reached through file links.

`interfaces_sha256` maps the file names passed with
`--interface` and `--codegen-interface` to their SHA-256 digests. Earlier
manifests without this field have unknown interface inputs. The exporter
and reviewer require exactly the twelve dependency interface names in this
family, one pair for each library crate except `std`. A changed dependency
layout requires updating that inventory before comparing exports. The exporter
compares these files, library sources, compiler, checker library and crate list before
and after export. Keep the layered source tree and build directory fixed
throughout the run. These checks cannot detect an edit that is reverted
between observations and do not seal the source tree.
Before publishing, the exporter checks every trait method reference against
the declaration in the seven streams, including its parameter count and any
inherited clauses listed as complete. The manifest still counts functions
whose raw records omit inherited clauses. A declaration with no clauses is
valid. Run `python3 test-stdlib-contracts.py` to exercise the validator.
These are source contracts, so matching exports establish
neither proof status nor equality of final theorem statements.

### Reviewing a standard library upgrade

Run `python3 stdlib-contracts.py --compare OLD NEW` on two fixed export
directories. The command revalidates the seven streams and checks their
counts and byte hashes against each manifest. Exit 2 means invalid input.
On success it prints one JSON object (`rattle.stdlib-contract-diff.v1`).
Exit 0 means identical manifest and stream bytes. Exit 1 means review is
required, even for a tool change with identical exports or a reordered stream
with identical records. The additive `changed_sources` field lists crates
whose source inventories differ. If either manifest is v1, it is null and
review is always required. Re-export both pins with v2 for a comparison
that can return 0. Keep the report with both pin identifiers, the
reviewer's name and the decision. Bind the decision to both manifest hashes.

`changed_streams` lists crates with different stream bytes. Inspect those
files alongside `records`, which lists added, removed and modified type and
function lines by stream, kind and path. A change in a trait declaration can
also affect a byte-identical implementation in a different crate. Look for
`change: inherited` and `changed_declarations` even when the implementing
crate is absent from `changed_streams`. Positions and spelling count as
changes. The report follows explicit `contract_from` links only. It cannot
recover [omitted methods](../rattle/docs/CONTRACTS-JSON.md#what-isnt-in-the-list)
or establish semantic equivalence. Verify the tool inputs separately.

When the reviewer requests review and `records` is empty, start with
`manifest_fields_changed` and `changed_interfaces`. A byte change with
identical parsed fields sets `manifest_serialization_only`. For each
changed stream, `stream_details` lists changed header and footer fields
and whether only their serialization changed. Stream `order_only` means
the same raw lines were reordered. These cases still require review.

Within each detail, `header_env` compares observed lookup names, optional
flags and presence flags with multiplicity. Its own `order_only` concerns
just that sequence. If either list is absent or malformed, its availability
flag is false and the deltas and ordering result are null. This describes
header observations only. Body checks and purity require separate evidence.

## Tests

Run `cargo test --locked -p antt-facade --lib --test check` in
`antt-link` to test the Rust checker boundary, including typed resource
limits. Run `cargo test --locked -p antt-terms --lib` in the repository's
`antt` directory to exercise step charges and active ceilings. For the
current limits of the command-line report, see
[the proof JSON format](../stack/cargo-rattle/PROVE-JSON.md#the-last-line).

- On Apple Silicon with `build/rattle-a64` and the ARM64 source tree ready,
  run `THREADS=2 python3 test-examples.py`. It builds temporary executables
  for byte search, transit joins and transfers, integer inference, workflow
  replay and journaling. It also runs the pipeline restart tests. These
  scripts use their own fixtures and require Python assertions enabled.
  They test execution and leave the shared standard library cache in place.
- `python3 test-replay-checks.py` checks that the replay harness rejects
  workers that hold back a reply until the next record or EOF, or reply
  while request bytes remain unsent. Each exchange limits output to the
  expected reply and waits at most ten seconds by default. The final
  exchange also checks both pipes reach EOF and the worker exits cleanly.
- `python3 test-budget.py` compares [Build accounting](examples/budget/README.md)
  after every reservation, commit, release and refusal with a Python ticket model.
- `python3 test-term.py` compares the [bounded expression evaluator](examples/term/README.md)
  under Rust and both native Rattle generators with an independent tree evaluator.
- On Apple Silicon, `python3 test-launcher.py` checks a call table edit with
  a restored timestamp, unchanged output, stale output and a failed rebuild.
- `python3 test-handles.py` runs the [handle ledger](examples/handles/README.md)
  and [transferable reservation](examples/reservations.rt) with both ARM64
  generators. It commits with two live observers and checks both close
  orders. Nine invalid programs check that handles and observers are
  consumed once and that a receipt or observer cannot spend a reservation.
- `python3 test-build-antt.py` uses a small offline Cargo project on
  macOS to check dependency edits, redirected output, Clang timestamps,
  independent checkout paths and a missing lockfile.
- On Apple Silicon, `python3 test-rate.py` compares the two native Rattle
  generators with an independent Rust `u128` implementation and Python
  integer arithmetic over 183,377 triples. [The guard](examples/rate/guard.rt)
  reads decimal lines of `numerator denominator limit_per_million` and
  writes one byte per line. Zero means above the limit, one means at or
  below it, and two means a zero denominator or a limit over one million.
  The Rattle reader uses a 64 KiB input buffer and keeps one decision per
  row until it has accepted the entire batch. A malformed row exits with
  status 2 and no decisions. An input error or invalid UTF-8 anywhere
  exits with status 1 and no decisions, even after a malformed row.
  The tests also compare these outcomes with Rust for split characters,
  long numbers, overflow, whitespace and late failures.
  Both Rattle builds are unproved. This is an execution test only.
- `python3 test-fields.py` checks the [field decoder](examples/rate/fields.rs)
  on Apple Silicon. A signed adjustment must lie between a narrow floor
  and a signed 64-bit ceiling. An unsigned counter must fit both a narrow
  allowance and a 64-bit remaining budget. Each narrow value uses the
  low 8, 16, 32 or 64 bits of a decimal wire word. The test exercises
  each 8-bit comparison exhaustively, then checks wider boundaries and
  random words. It also flips each bit of six wire words at coupled
  boundaries. Both Rattle generators and rustc must agree with Python
  on all 319,468 results. The shared Rust-dialect fixture tests execution
  only. It does not prove a guard or guarantee calls survive optimization.
- On Apple Silicon, `python3 test-ffi.py` uses the native compiler in
  `build/rattle-a64`, rustc with edition 2024 and Apple Clang. It compiles
  the same caller with rustc and Rattle against a shared C library. The
  baseline callers use optimized C and the optimized callers use unoptimized
  C. Each checks thirteen results, including 128-bit arguments starting in
  odd registers, float aggregates on the stack and a 17-byte result.
  Two cases pass and return a 24-byte aggregate with a trailing scalar.
  Seven or eight leading words put the copy pointer in the last argument
  register or on the stack. Each case exercises 64 single-bit inputs.
  This covers fixed-arity imports. Callbacks and variadic calls remain
  outside the native port's supported scope.
- `check-o3.py` and `differ.py` compare stdout and stderr byte for byte,
  including numbers that resemble addresses or durations. For the printers
  fixture, stdout may interleave `ab` and `xy` while preserving each pair's
  order. Matching nonzero exits show agreement only. The optimizer check
  rejects matching crashes unless [the exact test](program_outcome.py)
  expects that signal, stdout and diagnostic form. Some deliberate aborts
  are silent. The shard plan includes the expected output files. A matching
  diagnostic form alone cannot establish the cause of a panic.
- `python3 check-o3.py programs/linux/signals` waits for the fixture's exact
  readiness line before sending TERM. Each generator must exit normally with
  status 15. The runner drains both pipes under one deadline, rejects extra
  output and retains the last 100 unexpected bytes per stream for diagnosis.
  This checks the observed exit status. A program that exits with 15 on its
  own just as TERM arrives could also pass. Run `python3 test-signal-runner.py`
  for the protocol controls.
- To check coverage across separate `check-o3.py` runs, use a fresh directory
  for each run and the same Git checkout and build on every shard.

  ```sh
  receipts=$(mktemp -d)
  for shard in 0 1 2; do
    python3 check-o3.py first_programs "$shard/3" --source-tree --record "$receipts" || exit 1
  done
  python3 check-o3.py first_programs --source-tree --verify "$receipts" 3
  ```

  Verification recomputes the sorted round-robin assignments and checks the
  exact program names and outcomes for every shard. Receipts bind the Git
  revision, substring, root source hashes, runner and build scripts, compiler
  and seven standard library artifact sets. The adjacent checker library,
  when present, and the signals fixture's expected output, when selected,
  are also hashed. An empty shard, skip, difference,
  duplicate receipt or changed plan fails. Diagnostic `--allow-skipped` runs
  cannot record results. The optional `--source-tree` flag also binds the
  directories described below. Supply it on every shard and during verification.
  This check assumes trusted workers and a stable checkout. It cannot prove
  correctness or detect reuse of a complete prior run with identical inputs.
  Run `python3 test-o3-shards.py` for the accounting tests.
- `samples-mac.sh` compares the programs in `tests/first_programs` with their expected output.
- `python3 differ.py [SUBSTRING]` compares the macOS and Linux builds from
  `build.sh`. It requires Docker and a `rattle-builder-amd64` image with
  Python 3. Rebuild older images with
  `docker build --platform linux/amd64 -t rattle-builder-amd64 .`.
  The Linux side on Apple Silicon is an emulated compatibility check.
  Ordinary exits must agree in status, stdout and stderr. Matching nonzero
  exits show agreement only. The six documented first-program panics
  require matching SIGILL, panic diagnostics and the checked-in stdout.
  Other signals, timeouts, skips, missing results and empty runs fail.
  Each comparison needs a fresh results directory and successful guest
  completion. The guest publishes each status after both streams, with
  SHA-256 digests of their bytes. The reader rejects duplicate JSON keys
  and mismatched streams. Digests alone cannot show that a run is fresh.
  Run `python3 test-differ.py` for local controls without Docker.

  To repeat a reviewed selection, use fresh output paths. Review the
  inventory before the second command. Omit the substring on both commands
  to select every discovered root.

  ```sh
  python3 differ.py first_programs --source-tree --inventory selection.json
  python3 differ.py first_programs --source-tree --expect selection.json --record comparison.json
  ```

  The inventory lists each relative root, source SHA-256 and execution
  mode. Panic and signal cases also bind the expected output fixture.
  The driver checks the exact selection before compiling and again after
  comparison. The Linux runner checks its executable and binds its result
  to the root, selection, executable and readiness input. Local names
  such as `t0` can denote different roots in different runs.

  The report includes the selection, its digest, whether `--expect` was
  supplied and a row for each root. Each completed pair records the two
  executable digests, exit statuses and output digests. Compare outcomes
  across targets, whose executable bytes normally differ. A report can
  contain `different` or `skipped` rows. Require exit zero and all rows
  `same` before counting a successful comparison. A runner failure or
  changed selection can leave no report.

  **Source directories for both runners.** Without `--source-tree`,
  version 1 selects program roots and the named fixtures. The flag opts
  into version 2 selections and reports or shard receipts. Mixing modes
  fails verification. Each scan includes the entire test tree, the
  checkout's `rattle/third_party`, and the effective `library`, `logic`
  and generated `build` directories. For `differ.py` these are under
  `build/tree`. For `check-o3.py` the latter three come from the ARM64
  overlay in `build/arm64/rattle`. Use a complete checkout and keep
  reports and other outputs outside these directories. An unrelated file
  added anywhere in them changes the inventory even with a substring filter.

  The `rattle.source-tree.v1` object gives one SHA-256 per directory.
  It covers sorted entry names, file bytes, link targets and their contents.
  Relative links retain their spelling. Absolute links are expressed
  relative to the checkout, so recreate them when moving a build.
  The scan refuses missing, cyclic or external links, links through a
  symlinked parent, special files and ambiguous case-folded names.
  It rereads the trees before and after a recorded run. File timestamps
  and permissions do not participate. Keep inputs stable throughout.
  An edit restored between scans can escape detection. This directory
  inventory cannot account for arbitrary reads elsewhere, prove which
  files built a precompiled library or identify the execution environment.
- `prover-mac.sh` runs the prover's own tests, in `tests/prover`.
- `bash elf.sh build/rattle` uses the separate ELF-producing compiler and
  source tree from `build.sh`. It checks the x86-64 ELF headers of all the
  samples before installing them in `build/elf`. Run `python3 test-elf.py`
  for the staging and failure controls. Header checks alone cannot establish
  that a sample runs correctly on Linux.

## Limits

- **The LLVM path is tested through execution.** The proofs for the native ARM64 backend do not cover `rattle-arm64`, LLVM or `runtime.c`.
- System calls that `runtime.c` lacks fail with `ENOSYS`, and `rattlec` warns of them. It lacks `epoll`, `inotify`, `io_uring` and whatever else is only Linux's.
- `std::env::consts::ARCH` still says `x86_64`, and `target_os` is `linux`.
- A call through an `extern "C"` pointer isn't translated, nor is a program's own C or Rust import.
- The SHA-256, gather, scatter and masked memory operations aren't translated. No source lowers to them yet.
- A type that nests more than `--max-type-depth` deep aborts on x86-64, and may just work here.
- An `asm fn` is x86-64's, so it can't run here.

## Changes outside this folder

AnTT tells its builds apart by the executable's build id, which it read through `/proc`. On macOS it now reads the executable's `LC_UUID`, in `antt/crates/antt-process-sys` and `antt-elab`. Without that, one step couldn't read a proof that another wrote.

## Building with less memory

Set `RATTLE_JOBS=2` for `from-seed.sh` or `native.py` on a memory-constrained
machine. This limits concurrent crate builds and gives the main crate a
separate turn with at most two threads. The default still favors throughput.
For a single program, `THREADS=2 ./compile.sh example.rt` limits compiler
threads instead. Neither setting is a hard limit on resident memory.

An unchanged native build checks the installed executable against the link
key and skips the link if the inputs and output match. A changed library
image, damaged executable or interrupted link forces a new link.
Every step hashes the compiler and its adjacent `libantt_link.dylib` when
present. Adding, replacing with different bytes or removing that checker
invalidates every step, even without an output `--image`. The new keys
cause a one-time rebuild of older caches.
Each invocation hashes the outputs it validates or writes. Later steps can
reuse those digests while the file identity, size, modification time and
change time match. The next invocation validates the bytes again.
If the driver detects an input change during compilation, it fails the
build. It checks each crate's source file list and file metadata again
before installing or accepting a cached executable. The scan follows
linked module directories and rejects directory cycles. Retry once edits
have stopped. Keep build outputs outside crate source directories,
including directories reached through links.
For release builds use an immutable checkout and a private output
directory. The checks cannot prevent an edit after the final scan.
Run `python3 test-native.py` for the cache regression tests.

`native.py --extra` treats each supplied crate as application code. Its source
steps enable runtime checks and Rust-style narrowing casts, as in `rattle build`.
This also applies to extra dependencies and when selecting the proved generator.
Generator selection alone gives no application verdict. The seed manifest's
bootstrap settings are unchanged. With a current native compiler, run
`python3 test-native-extra.py` to check narrowing and sign extension in a
dependency. Each generator returns 1,572,864 words for comparison, covering
all 16-bit values and selected 32-bit ranges under four discarded prefixes.
The test also requires an overflow diagnostic at the expected source line.

By default the compiler sees absolute paths for `--extra` roots. They can
appear in the executable. For builds in different checkouts with the same
directory layout, add `--relative-roots`. The driver resolves each supplied
root from the invoking directory as before, then passes it relative to the
compiler's working directory (`TREE`). This can change paths in diagnostics
and `file!` output. Keep the relative layout fixed, including symlink
destinations. Other build inputs such as `--env` values remain unchanged.
For example, `file!` in a dependency's exported macro names the caller's
source file. In a function defined by the dependency it names the
dependency's file. Both paths follow the selected mode.

For example, build the formatter from `port-macos` after preparing the
compiler layout. Compare `build/fmt/rattle_format` across fresh checkouts.

```sh
python3 native.py build/fmt rattle_format --relative-roots \
  --extra format=../rattle/tools/format/src/lib.rt,core,base,walk,goal_lemmas,syntax,std \
  --extra rattle_format=../rattle/tools/format/cli/src/main.rt,core,base,goal_lemmas,std,format
```

Name the extra crate on each source option, as in `rattle build`. For example,
from `port-macos` the conditions fixture enables a feature in its caller only.

```sh
src=../rattle/tests/dialect/conditions
python3 native.py build/conditions conditions -O3 \
  --extra "gauges=$src/gauges/src/lib.rs,core,std,alloc" \
  --extra "conditions=$src/src/main.rs,core,std,gauges" \
  --feature conditions/loud
build/conditions/conditions
```

Use `--feature CRATE/NAME`, `--no-debug-assertions CRATE`, `--edition CRATE/YEAR`
or `--env CRATE/NAME=VALUE`. Repeat options for multiple features or variables.
Editions 2015, 2018, 2021 and 2024 apply to Rust dialect files. Compile-time
variables can contain spaces and equals signs, and can be empty. The last
assignment to a variable in a crate wins. Quote the whole argument in
the shell. Each setting applies to a reachable `--extra`
crate and enters its source cache keys. Unknown options are rejected.
Run `python3 test-native-options.py` with a full checkout to exercise these
settings against repository fixtures in both generators.

`compile.sh` uses Python 3 to check the standard library cache. Its stamp
tracks the compiler, its adjacent `libantt_link.dylib` when present, crate
list, target flags, cache helper, library source paths and all five
outputs per crate. It checks file identity, size and
nanosecond modification and change times. A metadata-only change can
trigger a conservative rebuild. Keep release inputs immutable. Neither
incremental cache establishes a hermetic proof verdict.

Readers share a lock on `build/std.lock` through the compiler process.
A refresh waits for existing readers, including incremental sessions,
to finish. Close their standard input to let a waiting refresh proceed.
Keep the lock file in place. `IS_FRESH=1` skips validation for an already
prepared, fixed tree, while still taking the reader lock. Programs reading
`build/std` directly need to coordinate with writers themselves.
Run `python3 test-stdlib-cache.py` for cache and lock regression tests.

Run `./compile.sh --incremental example.rt build/example` to build once and
keep the compiler running. Save an edit and press Return to rebuild. Each
build prints `ok` or `failed`. Run the executable from another terminal after
`ok`. A failed build removes the previous output from its public path.
Send EOF (Ctrl-D on an empty line) to finish.

After running `compile.sh` once to populate `build/std`, run
`python3 test-incremental.py` to check the native compiler's `build --incremental`
mode. The test compares signed executables with clean builds after an edit,
a failed build, repair and revert. It switches and renames modules with
identical output, then edits the newly selected file or a nested child
while preserving file size and modification time. A broken inactive module
must leave the program working. A broken active one must remove it.
The test also builds the compiler's `memo` crate
with a client that offers two different values for one key. Both sequential
fills and a final read must return the first value. The compiler keeps
compiled batches between edits and relinks the full Mach-O file on each
successful build. The test also checks that a single-threaded compiler
releases temporary link data between builds. After ten warmup rebuilds,
idle resident memory must grow by less than 32 MiB over 40 unchanged
rebuilds. Rebuild the compiler first if it predates this fix.

For a clean comparison, use `--baseline` with `rattle build` or
`--proved` with `compile.sh`. The default
clean build uses the optimizer on arm64. Explicit `-O3` is incompatible with
`--incremental` and `--watch`.

For proof work use a complete source tree, including AnTT's linked sources
and the x86 model. In `rattle/compiler/backend/arm64`, run `python3 prove.py logic`
before `bash prove-all.sh`. Parallel theorem checks default to at most four
jobs, limited by visible CPUs, with one thread per prover. Serial stages
use up to twelve visible CPUs. Set `RATTLE_JOBS=1` on a one-core worker
or when memory is tight. Setting a job count also defaults serial stages
to one thread. Use `RATTLE_PROOF_THREADS` to override threads per prover.
On Linux the default also respects a visible cgroup v2 CPU quota.
Set both limits explicitly when the worker hides its quota.

Contract reuse checks the native checker alongside the compiler and verifies
the saved contract's contents. Older stamps rebuild once. A failed
interface, contract or theorem now fails the runner. Inspect the per-crate
logs in `port-macos/build/proved` before deleting proof caches. These
checks do not establish correctness of the optimizing ARM64 generator.
