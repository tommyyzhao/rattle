# Rattle CLI on Linux ARM64

This experimental single-threaded compiler runs on little-endian Linux
AArch64 with 4 KiB or 16 KiB pages. Use trusted inputs and keep the kit
together. The launcher sets a 64 MiB stack limit. It needs Bash and a hard
stack limit of at least 64 MiB. Run these commands in the unpacked kit.

```sh
./rattle --version
./rattle --print target-list
./compile-native.sh witness.rt add
./add 11 5
./compile-native.sh --release chains.rt arithmetic
./arithmetic 11 5
python3 test-cli.py .
```

The examples print `16` and `27 11 66 5`. To use the single-process
build with the precompiled library, run in Bash

```bash
libs=()
for c in core os access heap global alloc std; do libs+=("$c=$c.rti"); done
./rattle build --unproved --crate-name witness --output result \
  --library-crates core,os,access,heap,global,alloc,std \
  "${libs[@]}" witness=witness.rt,core,std
./result 11 5
```

Use `-O3 --whole-program` for whole-program optimization. Each link is
unproved. A specialized build may fall back to baseline for a generic
function. Use `--no-fallback` to require a diagnostic instead. The
compiler accepts only aarch64-linux. It refuses incremental builds,
more than one Rattle worker, arbitrary hosted images and the upstream
machine verdict. For hosted kits the ABI test deliberately creates a mismatched copy of
the installed image and expects the host to reject it.

## Fast edit loop on Linux ARM64

Use an installed standalone CLI kit. For an older 211-crate kit copy
`dev.sh` beside `front` and mark the script executable. From the app's
directory, with `KIT` set to an absolute path:

```bash
export RATTLE_DEV_CACHE="$(mktemp -d)"
"$KIT/dev.sh" check main.rt
"$KIT/dev.sh" run main.rt arg1 arg2
```

`check` type-checks bodies through MIR. `run` builds a baseline executable
and passes through arguments, standard streams and exit status. Both are
developer feedback only. Neither verifies proofs. Keep release and proof
checks separate. Use a simple crate filename such as `main.rt`.

The optional cache must be a dedicated private directory on an executable
local filesystem, used only with trusted inputs and an immutable installation.
It contains source text and native code. Do not share it between users or
accept a downloaded cache. Unset the variable to bypass reuse. Remove the
directory after the session. Keep inputs stable during a command. In
particular, do not switch symlinks or replace a kit during a build.

Only silent successful checks are remembered. The native check helper
records the working directory, source paths and exact length-prefixed
contents. An invalid edit followed by an identical repair can reuse the
last successful check even when a rename replaced the source inode.
The shell-only check may still recheck on metadata changes. Both modes
track the launcher and any separate hosted compiler image. The run path
checks the working directory, source paths and hashes, verifies the
executable hash, tracks the installed compiler and
library files by metadata, and uses a lock when replacing the executable.
A hit still runs the binary. There is one entry per mode. Simple modules
are eligible when the root begins with one or more lines of the exact form
`mod helper;` and each sibling is a regular file such as `helper.rt`.
Both modes include every sibling in the key. A second candidate directory,
a symlink, or another occurrence of `mod`, `include`, `env!`, `path` or
`macro` bypasses reuse conservatively, even inside comments. An edited
source goes back through the compiler.

On Linux ARM64, `install-cli.py` now builds and probes a static
`dev-check` helper when `cc` is available. This avoids separate shell
utilities for metadata, content comparison and publication. The helper
still invokes the same compiler on misses. Missing static libraries,
a failed build or a failed probe leave the shell implementation in place.
Pass `--no-dev-check` to avoid invoking the C compiler, or remove the
helper before starting a session to use the shell implementation.
To add the helper to an older kit containing the current C source:

```sh
cc -O2 -static -s -Wall -Wextra -Werror "$KIT/dev-check.c" -o "$KIT/dev-check"
```

From this repository directory, with Blood and Clang on PATH, run:

```bash
python3 test-dev.py "$KIT"
python3 bench-edits.py "$KIT" --layout both --sizes 1 100 500 --rounds 7 --gate
```

The benchmark uses a fresh project for each size and mode. After one warmup
cycle it alternates language order each round. Each cycle edits the first
helper, repeats without writing, introduces a type error and repairs it.
With `--layout module`, only the sibling changes. The entry point stays
fixed. The default `single` edits one file and `both` exercises both layouts.
Every helper contributes to the printed result. Timing includes file writes
when applicable, process startup and, for run, execution. The gate requires
each median to be at most 1.10 times Blood's median. It excludes setup,
model inference, test discovery, proofs and clean toolchain builds.

[Axon timings](bench-edits-axon.json) record one exclusive ARM64 run
against Blood 0.0.30 with Clang 19.1.7 and the 211-crate Rattle kit
from 783f76b06. All 24 medians passed on these generated single-file
programs. For 500 helpers, an edit through execution took 237 ms for
Rattle and 828 ms for Blood. This is a developer-mode comparison. It
does not measure optimized program throughput, multi-crate invalidation,
agent reasoning time or Blood rebuilt from a newer checkout.

[Moto timings](bench-edits-moto.jsonl) record the broader gate on an
exclusive ARM64 worker (Workpool `rt80-native`, seven measured rounds,
one warm-up, same Blood archive, Clang version and compiler ELF as above).
The optional helper was built with `cc -O2 -Wall -Wextra -Werror`.
All 24 run cases and 21 of 24 check cases passed. The gate failed on
one-function module checks for edit (1.37× Blood), reject (1.51×) and
repair (1.39×). The worker and tool versions matter. These timings alone
cannot establish parity for the whole development loop.

## Persistent developer checks

The optional Linux staging step adds `mir --incremental` to a separate
compiler. It checks the entire crate with an incremental driver session,
reads its root and dependencies on each request, and keeps library
interfaces in memory. It emits neither a MIR file nor a proof. Use a
fresh, disposable rebuild tree. Keep the normal compiler for releases.

From the directory containing the extracted rebuild tree and a matching
standalone kit, set `L` to this checkout's Linux ARM64 directory and `KIT`
to the absolute kit directory. Use a staged archive that supports `--optimize-everything`. The staged
`bootstrap.py` contains extra frontend dependencies. Keep them when
updating build profiles in an older archive.

```sh
ulimit -s 65536
python3 "$L/stage-check-session.py" rattle-rebuild
python3 rattle-rebuild/port-macos/linux-arm64/cli-build.py \
  --standalone "$KIT/rattle-compiler.elf" session-build \
  --generations 1 --optimize-everything -j 2
CHECKER="$PWD/session-build/rattle-compiler.elf"
python3 "$L/test-check-session.py" "$CHECKER" "$KIT"
python3 "$L/bench-edits.py" "$KIT" --layout both --sizes 1 100 500 \
  --rounds 7 --session-compiler "$CHECKER" --gate
```

For an agent that edits a crate rooted at `main.rt`, import
`CheckSession` from `check_session.py` in this directory. Use one context
per workspace. Only edit files between replies and keep the compiler and
libraries immutable until the session closes.

```python
with CheckSession(compiler, kit, workspace) as session:
    result = session.check()
    # Apply an edit to the workspace, then request the next check.
    result = session.check()
```

A result has return code 0 or 1 and diagnostic bytes in `stderr`.
The Python client restarts the process after 128 requests by default
to bound retained edit history. Use `max_checks` to change the interval.
Each new process incurs a fresh startup cost.
A timeout, broken stream or failed reload invalidates the session. Close
it on an exception. The client discards the failed process before rethrowing. The compiler answers once at startup and once per
newline on stdin. It writes diagnostics before the corresponding `ok` or
`failed` line on stdout. EOF closes the process. Use each reply to decide
whether a check passed. A clean shutdown alone has no such meaning.

The benchmark labels persistent checks with `session: true`. Startup
occurs in the discarded warm-up. Blood still runs its normal CLI for
each edit. The run cases use the original kit for compilation and launch
a fresh application every time. These are warm workflow measurements,
separate from cold, single-invocation and release performance.

[Pixel timings](bench-edits-session-pixel.jsonl) used the baseline session
compiler `f16c1d37e` (Workpool `rt80-warmbase`, Blood 0.0.30, Clang 19.1.7,
seven rounds). 41 of 48 case medians passed. All seven misses were
500-function cases. The worst ratio was 1.283 times Blood.

[Axon session timings](bench-edits-session-axon.jsonl) used the optimized
session compiler `608f02b58` on an exclusive Linux ARM64 worker
(Workpool `rt80-optimized3`, Blood 0.0.30 at `a0f93d20`, Clang 19.1.7).
The run cases used the original `2c2b49850` compiler and shell driver.
All 48 medians passed in seven measured rounds. The largest Rattle/Blood
ratio was 0.591 for rejecting a one-function module in run mode. Editing
a 500-function sibling took 6.50 ms to check and 233.77 ms to run, versus
124.72 and 914.88 ms with Blood. This run preceded the Python client's
timeout recovery and 128-check recycle limit. Each series used 32 checks
with no transport failure. The Pixel and Axon runs used different hardware,
so they do not isolate the effect of compiler optimization.

The baseline checker also rebuilt itself on Moto (Workpool
`rt80-fixedpoint`, two generations, three build jobs). Both images had
SHA-256 `f16c1d37e46ea658701899496a793e4e571420bf81062577950a8125199dcd47`.
All 210 interfaces, 210 crate files and 212 objects matched byte for byte.
The optimized seed built generation one in 25.6 seconds. The baseline
compiler took 775.2 seconds for generation two. The resulting compiler
matched fresh checks on all 11 edits and recoveries, including a restart
after request eight. This fixed point covers the baseline session build.
The optimized session benchmark used only one generation.

### Optimized session compiler fixed point

Use the same staged source as above, changing the build to
`--generations 2 --optimize-everything -j 3` with a fresh destination.
The [Moto comparison log](check-session-fixedpoint.log) from Workpool
`rt82-optfixed` uses shortened temporary paths. The first generation,
built with the `2c2b49850` standalone seed, and its self-rebuild both
produced SHA-256
`608f02b58bc9687e28d6da511d32ff120b7704708cf2135b1f2081cb74d118b4`.
This also matches the earlier single-generation Axon image.

The byte comparisons covered the baseline and optimized images, 210
interfaces, 210 codegen interfaces, 212 baseline objects, seven library
MIR files, 204 compiler MIR files and 211 optimized objects. The logged
23.2 and 30.1 seconds cover only the baseline build and link within
each generation. Both full optimization passes, session tests and
compression ran in 714.4 seconds combined. The sampled peak for the job
was 2,453,639,168 bytes. The transport checks and 11 comparisons with
fresh diagnostics passed before artifact collection. Workpool reported
exit 125 when collecting the 21,488,671-byte gzip, so this run provides
comparison evidence without a downloadable compiler. Reproducibility
does not prove the semantic correctness of the compiler.

### Cross-module application edits

`bench-words.py` exercises a small word statistics application in each
language. The scanner uses byte slices, short-circuit bounds checks,
loops and conditional accumulation. A separate caller prints the sum
of squared word lengths plus a per-word bonus. An independent Python
calculation checks every successful run. Each round changes the bonus,
checks again without writing, renames the public function without changing
the caller, repairs the caller, introduces a type error, repairs it and
changes the input. Each measured edit touches exactly one file. Both
rejections require exit status 1 and a diagnostic identifying the missing
name or expected integer type. The two languages alternate order between rounds.

```sh
python3 bench-words.py "$KIT" --rounds 7 --gate
python3 bench-words.py "$KIT" --session-compiler "$CHECKER" --rounds 7 --gate
```

The first invocation uses fresh CLI processes for both languages. The
second keeps Rattle checks warm. Both discard one complete warm-up cycle
and require each of the 14 paired medians to meet the 1.10 threshold.
The timed run includes recompilation and process execution. The source
contains the input, so this does not measure filesystem or network I/O.

[Fresh-process measurements](bench-words-axon.jsonl) on exclusive ARM64
Axon (Workpool `rt82-words`, Blood 0.0.30 at `a0f93d20`, Clang 19.1.7,
standalone `2c2b49850` with the shell driver) passed all 14 cases in
seven rounds. The closest case was checking the type repair, at 95.56 ms
for Rattle and 97.95 ms for Blood. The body edit through execution took
168.80 ms and 751.93 ms respectively. These figures describe this small
two-module application with warm filesystem caches.

[Session measurements](bench-words-session-moto.jsonl) on exclusive
ARM64 Moto (Workpool `rt82-words-session`, same Blood and Clang versions)
passed all 14 gates in seven rounds. The worker rebuilt the session
compiler, checked the complete optimized image digest against the fixed
point above, and passed the transport and 11 differential checks before
measurement. The body edit took 1.10 ms to check with the warm session
and 32.14 ms with a new Blood CLI process. Run mode still used the
ordinary standalone kit. Its largest ratio was 0.466 for type rejection.
The different hardware precludes inferring a session speedup from the
Axon and Moto timings.

### Four-file invoice workload

`python3 bench-words.py "$KIT" --workload invoice --rounds 7 --gate`
uses a root, invoice scanner, decimal digit decoder and pricing module.
The scanner consumes 257 semicolon-terminated quantity/price records,
computes integer discounts and rejects a malformed final record.
A separate Python oracle splits the records and calculates the expected
output for each run. The eight cases per mode include both a public
rename that breaks a dependent module and a repair in that dependent
module. Each measured change must modify exactly one source file, and
the unchanged case must modify none. The timed interval includes the
edit and diagnostic or program execution. The input is embedded in the
source. This is a small fixed-format workload, without full CSV quoting,
database access or disk ingestion.

The [shell baseline](bench-invoice-moto.jsonl) on Moto (`rt82-invoice`)
passed 13 of 16 medians. Pricing body edits, type rejection and type
repair took 1.246, 1.202 and 1.248 times Blood respectively. The
[native helper trial](bench-invoice-native-moto.jsonl) on the same worker
(`rt82-native-invoice`, dynamically linked helper) passed all 16. Both
used fresh CLI processes, Blood 0.0.30 at `a0f93d20`, Clang 19.1.7,
the `2c2b49850` standalone compiler and seven measured rounds after
one warm-up. The trial used a separate worker allocation from the
baseline. Only check mode uses the helper.

The [static installer configuration](bench-invoice-static-moto.jsonl)
also passed all 16 on Moto (`rt82-static-invoice`). Its highest ratio
was 1.0093 for the type repair, 28.93 ms versus 28.67 ms. To test the
installer with a standalone kit containing the matching interfaces and
MIR, run `python3 test-install-dev.py "$KIT"` on Linux ARM64 with a static
C toolchain. It exercises both drivers and a failed link leaving a
partial output.

The Bash fallback reuses the module scan to length-prefix source paths
and bytes, checks read lengths against file sizes and overlaps metadata
collection with compilation on definite misses. Its private record is
published by atomic rename. On [Pixel](bench-invoice-shell-pixel.jsonl)
(`rt82-shell86`, seven rounds, same compiler and Blood versions) 13 of
16 medians passed. Body, type and repair checks were 1.212×, 1.625×
and 1.142× Blood. The hardware differs from the Moto baseline. Use the
static helper where available.

On exclusive Axon, Workpool `rt83-app` reproduced the optimized session
compiler digest above and ran the same invoice workload twice. Both the
[fresh-process helper](bench-invoice-native-axon.jsonl) and the
[persistent checker](bench-invoice-session-axon.jsonl) passed 16 of 16
cases. The first used the dynamically linked helper. Only the second
kept the Rattle process warm for checks. Both ran the ordinary standalone
kit for run cases. The largest check ratios were 0.937 and 0.035
respectively. These are separate seven-round trials on one worker,
with the same Blood and Clang versions as on Moto. Neither includes
compiler installation, proof checking or agent inference time.

### Migrating twelve consumers of one API

`python3 bench-words.py "$KIT" --workload fanout --rounds 7 --gate`
builds 14 files. Each of 12 zones calls the same tiered tariff function.
A rename breaks all consumers. Updating six must still produce an error
with the old name, and updating the remaining six must restore the
computed bill. The benchmark checks the exact number of edited files
and uses a separate calculation of total usage and excess charges.
It also tests body edits, unchanged requests, a type error, repair and
changed input. All eight cases run in both check and run modes.

With the static helper installed and the private cache configured,
`"$KIT/dev-check" check main.rt` selects flat modules directly. Use
an explicit path to the executable. For other root names, ambiguous
dependencies, files over 1 MiB or more than 128 siblings the helper
delegates to `dev.sh`. Both paths require stable inputs during a check.
Run `python3 test-dev.py "$KIT" --direct` for the direct path and add
`--direct-check` to the benchmark to time it. Run mode always uses
`dev.sh`. The persistent alternative takes `--session-compiler`.

The [Pixel trial](bench-fanout-static-pixel.jsonl) (`rt82-fan87`)
used `dev.sh` with the static helper. All eight run cases and six of
eight checks met the gate. Body edits took 1.149× Blood and repairs
1.159×. These are seven measured rounds on an exclusive ARM64 worker
using Blood 0.0.30, Clang 19.1.7 and compiler `2c2b49850`.

A separate [Moto trial](bench-fanout-direct-moto.jsonl) with direct
checks (`rt82-direct88`) passed 16 of 16. The largest ratio was 0.824
for a type error. Different devices preclude treating these two trials
as a measure of the change in driver cost.

The [Axon comparison](bench-fanout-axon.jsonl) (`rt87-session`) ran
the same migration with the static helper through `dev.sh` and then
with the persistent checker. The first 16 rows are the fresh-process
pass, followed by 16 for the session pass. Both met every gate. The
largest check ratios were 1.0263 and 0.0672 respectively. A body edit
took 76.18 ms with a fresh Rattle process and 2.78 ms in the session.
Blood took 74.23 ms and 70.13 ms in the corresponding passes.

The worker rebuilt the optimized checker, reproduced `608f02b58` and
matched all 11 differential checks. Each pass had one warm-up and seven
measured rounds. Only the second pass kept the checker warm. Both
used the regular standalone compiler for run cases. The worker also
ran one regression round each for words and invoices. The two-pass
harness predates the optional direct driver field.

### Multi-level edits across 74 files

Run `BLOOD_OFFLINE=1 python3 bench-words.py "$KIT" --workload network --direct-check --rounds 7 --gate`
with Blood 0.0.30 and Clang 19 on PATH. The root totals eight regions,
each calling eight branches that share one tariff. A rename breaks 64
callers. The first 32 fixes must leave an error, and the next 32 must
restore the sum. Another edit updates eight regional surcharges together.
The harness checks edit counts, error status and diagnostic text, and
compares successful program output with an independent calculation.
One warm-up precedes seven measured rounds with alternating language
order. Project setup is excluded. These runs time fresh developer
commands with warm caches and unproved application builds.

Both exclusive Moto runs used compiler `2c2b49850`. All 18 ratios of
median command times passed the 1.10 upper bound in each run.

| Direct checker | Largest check ratio | Largest run ratio |
| --- | ---: | ---: |
| [Original, rt100-network](bench-network-before-moto.jsonl) | 0.951 | 0.654 |
| [Single pass, rt100-single](bench-network-moto.jsonl) | 0.957 | 0.652 |

The C driver now records bytes while scanning each source for module
dependencies. It avoids reopening every source to build the cache key.
The version change invalidates old records. [Pixel, rt100-cache](network-dev-pixel.log)
checked that direct and script invocations share records and that
changing only cached bytes for the root or either sibling forces repair.

To isolate driver cost in a disposable kit, build `dev-check.c` from
`2a92507a9` as `$KIT/before` and the current version as `$KIT/dev-check`
with `cc -O2 -static -s`. Run `python3 bench-driver.py "$KIT"`.
[Pixel, rt100-pair](bench-network-pair-pixel.jsonl) alternated the two
drivers over the same files with separate private caches. Each edit
had to replace the record and each repeat had to retain it. Over 41
rounds after warm-up, unchanged median time fell from 5.409 to 4.535 ms
(16.1%). Edited medians were 74.027 and 73.228 ms. This small difference
does not establish a reliable speedup on edits.

### Replacing 65 files in one edit

Run `python3 bench-projects.py "$KIT" --workload network --shared-home --atomic --rounds 7 --gate`
with the same kit and toolchain. The default project list stays at
words, invoice and fanout. Selecting network with atomic saves renames
the tariff API and its 64 callers and changes the rate. Each file is
replaced by a separate rename preserving its size and modification
time. Commands run after the batch finishes. The sequence rolls back
all 65 files, reapplies them with an unbound rate, fixes only the
tariff and repeats. Successful runs must print the expected bill.
Both commands must report the missing name on the broken revision.

[Exclusive Moto run rt102-migrate](bench-network-atomic-moto.jsonl)
passed all 12 medians. Each round started fresh projects with retained
user caches. Times include file replacement and process startup.

| Edit | Rattle check (ms) | Blood check (ms) | Rattle run (ms) | Blood run (ms) |
| --- | ---: | ---: | ---: | ---: |
| Rename and change rate | 33.84 | 137.67 | 87.90 | 556.93 |
| Roll back | 33.84 | 135.98 | 86.39 | 481.15 |
| Repair | 29.78 | 133.89 | 81.63 | 479.11 |
| Repeat repair unchanged | 1.60 | 8.31 | 22.93 | 35.05 |

These measurements cover generated projects with a flat file layout.
They do not include agent inference time or formal proof replay.

### Repairing one stale caller

Add `--stale-caller` to the network command above. After the successful
migration the harness puts one of the 64 callers back on the old API.
It rotates the caller across rounds and requires an error naming the
file and referencing the old symbol. It then restores that one file
by rename and repeats. Each success in run mode must print the oracle
answer. A failed build must not replace the last successful cache entry.

On exclusive Pixel, `rt103-pair` ran seven rounds per driver after
warm-up with Blood 0.0.30. The [original driver](bench-stale-before-pixel.jsonl)
at 24e1b923d took 72.87 ms to check the repaired caller and 204.37 ms
to run it. [Reusing identical content](bench-stale-repair-pixel.jsonl)
brought those medians to 5.14 and 68.82 ms. The stale run still took
132.22 ms against Blood's 97.87 ms. Driver versions ran sequentially,
with language order alternating within each version.

For `run main.rt` with the native helper, the driver now hashes the
same framed source stream the helper uses for checks. This avoids a
separate shell scan of 74 files. The pipeline must succeed before
reuse is allowed. Unsupported dependencies still bypass the cache.
The trusted kit and stable input assumptions above still apply.

[Exclusive Pixel replay rt103-stream](bench-stale-stream-pixel.jsonl)
passed all 18 medians over seven measured rounds. The stale run was
closest to the limit at 1.092×. This is a narrow margin on one device.

| Step | Rattle check (ms) | Blood check (ms) | Rattle run (ms) | Blood run (ms) |
| --- | ---: | ---: | ---: | ---: |
| Stale caller | 57.43 | 93.27 | 102.37 | 93.74 |
| Repair caller | 4.44 | 19.95 | 36.71 | 76.87 |
| Repeat | 4.07 | 18.97 | 36.92 | 75.69 |

[Exclusive Moto repeat rt104-repeat](bench-stale-stream-moto.jsonl)
used eleven measured rounds after warm-up. All 18 medians passed.
The highest ratio was again the stale caller during run, 39.14 ms
for Rattle against 42.27 ms for Blood (0.926×). Repair took 1.69 ms
to check and 13.76 ms to run, against 7.75 and 34.71 ms respectively.
These results are specific to the generated 74-file project.

### Full fresh-process comparison

The [exclusive Moto sweep](bench-direct-sweep-moto.jsonl)
(`rt88-sweep`) first ran the fanout baseline via `dev.sh` with the
static helper, then all three application workloads and both generated
layouts with direct checks. This file contains the 16 baseline cases
followed by the 94 comparison cases. Each row includes seven timings
per language after a warm-up. In the two fanout passes the median
unchanged check went from 4.68 ms to 0.98 ms and a body edit from
30.37 ms to 26.48 ms. Driver order was fixed across passes. The
languages alternated within each pass.

All 46 application cases and 45 of 48 generated cases passed. All three
misses were fresh checks of a one-function sibling module. Edit,
type error and repair took 1.250×, 1.334× and 1.239× Blood respectively.
The overall gate therefore failed. A persistent checker changes the
startup cost and is measured separately.

```bash
python3 bench-words.py "$KIT" --workload fanout --rounds 7
for workload in words invoice fanout; do
    python3 bench-words.py "$KIT" --workload "$workload" --rounds 7 --direct-check --gate
done
python3 bench-edits.py "$KIT" --layout both --sizes 1 100 500 --rounds 7 --direct-check --gate
```

### Stored layouts in fresh checks

The native helper now supplies `core.rtc` and `std.rtc` alongside the
matching interfaces. This lets the driver reuse dependency layouts.
Both files participate in the cache key. The helper still requests MIR
but discards the bytes via `/dev/null` and creates a temporary record
only for silent successes. Run `python3 test-check-layouts.py "$KIT"`
with the benchmark scripts in this directory to compare actual MIR
files, diagnostics and exit codes with and without layouts. Axon
(`rt91-compare`) passed 35 comparisons. `rt91-cache` passed replacement,
damage and repair controls for both layouts.

The [Moto layout sweep](bench-layouts-moto.jsonl) (`rt91-layouts`)
used the same versions and seven-round procedure as the preceding
sweep. The first eight rows are the previous direct driver on the
one-function sibling module. The next 94 are the updated driver and
ordinary run mode. 93 passed. The remaining miss was that module's
edit at 23.57 ms versus Blood at 19.68 ms. Rattle's rejection median
fell from 20.33 to 16.53 ms, and repair from 25.43 to 23.48 ms.
Blood's repair median varied from 20.26 to 54.36 ms across the two
passes, so the passing repair ratio needs replication.

### Experimental one-shot checks without MIR serialization

On a disposable Linux rebuild tree, run
`python3 stage-discard-mir.py rattle-rebuild` before `cli-build.py`.
This experiment changes only the staged compiler. For `mir --output
/dev/null` it runs the full body check, checks layout damage and renders
errors before returning. It omits the aggregate MIR copy, foreign function
collection and encoding. Use only for developer checks. Named outputs
continue through the regular writer. Keep the original installation
for comparisons. This experiment assumes the normal Linux null device.

Run `python3 test-check-layouts.py "$KIT"` on a kit containing the
rebuilt compiler to compare discarded checks against regular file
outputs. The test compares stdout, stderr and status on all three
routes and compares bytes for the two named-output routes. The
baseline rebuild on Moto (`rt91-discard`) passed the original two-route
comparisons and the direct cache and delegation tests. That unoptimized
compiler was much slower than the optimized kit, taking about 631 ms
to check the one-function edit. It is unsuitable for latency comparisons
against the optimized baseline.

The [Axon experiment](bench-discard-axon.jsonl) (`rt91-optimized`)
rebuilt one generation using `--optimize-everything -j 2` from the
`2c2b49850` standalone compiler. The staged compiler SHA-256 was
`f8159e9d95fa7b372d9c879e11a6e04604597f36a199634b2663ba19c9044ac0`.
It passed the expanded 35 comparisons including discarded output,
plus the direct-driver and cache tests.

The first 94 rows repeat the seven-round direct sweep. All 46 application
cases and 47 of the 48 generated cases passed. The one-function
module edit took 56.58 ms versus 49.21 ms with Blood (1.150×), so the
gate failed. The last eight rows repeat that module with `--rounds 21`.
All eight passed, including edit at 54.58 ms versus 51.78 ms (1.054×).
Keep both results. The repeat does not replace the original miss.
This experiment has no matched Axon run with the unmodified compiler,
so it cannot establish the effect of skipping serialization alone.

### Experimental exact interface checks

For a disposable one-shot compiler, stage both changes before the
optimized build described above.

```bash
python3 stage-check-snapshots.py rattle-rebuild
python3 stage-discard-mir.py rattle-rebuild
# After building and installing the experimental compiler in a copy of the kit
(ulimit -v 650000 && python3 test-check-edits.py "$KIT")
python3 test-check-layouts.py "$KIT"
python3 test-dev.py "$KIT" --direct
```

Only nonincremental `mir --output /dev/null` enables snapshots. The
driver keeps the original bytes of up to four eligible .rti or .rtc
files (64 KiB to 2 MiB each) instead of computing both edit hashes
on every read. Repeat reads must match. Before reporting success it
reopens each path and compares 64 KiB chunks through EOF. Other inputs
keep the existing edit checks. Dependency decoding and the cache key
are unchanged. The extra retained payload is at most 8 MiB, excluding
paths and allocator overhead. This trades memory for less hashing.

The test blocks the compiler at source open, changes a dependency
after it has been read and restores the original modification time.
The unoptimized Pixel rebuild (`rt93-stream2`) accepted the unchanged
control and returned exit 4 naming the changed file for each of four
single-byte edits. It also rejected truncation and sparse growth to
1 GiB under the address-space limit above. These checks cover edits
visible on reread. They do not make filesystem reads atomic.

The [Moto run](bench-snapshots-moto.jsonl) (`rt92-opt`) used the
earlier whole-file reread at commit `92b684c6c`. Its compiler SHA-256 was
`9f766ef01ade6e9a0f58b5b9e34f3dffef74013b62032e2198edff28ca873492`.
It passed the four single-byte controls, 35 diagnostic and MIR
comparisons and the direct driver tests. The first eight rows use
compiler `2c2b49850` on the one-function module for 21 rounds. The
next 94 use the experimental compiler on the complete seven-round
sweep. The last eight repeat the first workload with the experimental
compiler for 21 rounds. All three groups passed against Blood 0.0.30.

On the two 21-round passes, median Rattle check times for edit,
rejection and repair went from 22.95, 16.33 and 22.96 ms to 14.59,
12.40 and 14.57 ms. The worst ratio in the 94 cases was 0.807×
Blood for rejection. The original compiler ran first and both staging
scripts were applied together. The measurements cannot isolate either
change or establish peak memory, clean build or runtime parity.

The bounded version at `8b05ffd5a` reproduced itself in a
[two-generation Moto build](snapshot-self-moto.log) (`rt94-self`).
Run the following from the directory containing the staged tree, seed
kit and extracted validation kit with the updated proof scripts.

```bash
python3 rattle-rebuild/port-macos/linux-arm64/cli-build.py \
    --standalone "$KIT/rattle-compiler.elf" rebuilt --generations 2 --optimize-everything -j 2
python3 leaf-check/port-macos/linux-arm64/verify-shims.py rebuilt
```

The two compiler images matched each other and the independent Axon
build at SHA-256
`1ba418086130cd1de5ca32d1392eb25084e94ffd46242fb72392a4a0eb625dde`.
All eight comparison groups matched, including the 211 optimized objects.
AnTT checked the startup paths and 139 shims against this image. The
times in the log are for the baseline link before optimization. The
full job took 723 seconds including validation. The fixed point tests
reproducibility. It does not prove general compilation correctness.

The [bounded Axon run](bench-snapshots-axon.jsonl) (`rt93-bounded`)
uses the same row order as Moto and the same Blood release. It passed
the seven edit controls, 35 MIR and diagnostic comparisons, direct
driver tests, all 46 application and 48 generated cases, and all eight
21-round repeats. The largest Rattle/Blood median ratio in the 94-case
sweep was 0.681 for a 500-function module edit.

| One-function module check, 21 rounds | Original Rattle (ms) | Bounded Rattle (ms) | Blood alongside bounded (ms) |
| --- | ---: | ---: | ---: |
| Edit | 57.11 | 34.07 | 53.33 |
| Unchanged | 2.35 | 2.33 | 18.31 |
| Reject | 41.33 | 28.73 | 41.04 |
| Repair | 56.58 | 33.62 | 57.09 |

The original also passed the eight-case baseline on this allocation.
Compare within each device. The Moto and Axon sweeps use different
reread implementations. Both use fresh processes with the developer
driver's existing reuse rules. The shipped compiler is unchanged.

### Repeating the small-module gate on Pixel

Run `python3 bench-edits.py "$KIT" --direct-check --layout both --sizes 1 --rounds 21 --gate`.
The two exclusive Pixel jobs used Blood 0.0.30, the same developer
drivers and fresh compiler processes. Each discarded one warm-up and
alternated language order. The [original compiler](bench-small-before-pixel.jsonl)
(`rt105-small`, `2c2b49850`) passed 13 of 16 medians. The three misses
were sibling module checks. The [bounded rebuild](bench-small-bounded-pixel.jsonl)
(`rt105-bounded`, `1ba418086`) passed all 16.

| Sibling module check | Original (ms) | Blood alongside original (ms) | Bounded (ms) | Blood alongside bounded (ms) |
| --- | ---: | ---: | ---: | ---: |
| Edit | 63.26 | 51.30 | 33.99 | 52.29 |
| Reject | 48.85 | 38.30 | 29.97 | 38.29 |
| Repair | 63.80 | 51.42 | 33.69 | 51.87 |

The second job used the packer's paired staging function on an extracted
source tree, rebuilt the optimized compiler, verified its hash and replaced
the compiler ELF in a disposable copy of the same kit. These measurements
combine the staged changes and the optimized rebuild. They do not isolate
the contribution of either change.

### Editing a nested delimiter scanner

Run `python3 bench-words.py "$KIT" --direct-check --workload nesting --rounds 7 --gate`.
Three files define a depth weight, a scanner and a caller. A tilde
escapes the next byte. The scanner scores matched pairs at closing
time. The Python oracle strips escape pairs first and scores openings
with an explicit stack. Cases include a stale caller, a type error,
repair, premature closing, an unmatched opening, a trailing escape
and 4,096 nested pairs. Malformed data must produce zero. The harness
checks changed file counts and the result or expected diagnostic.

Two exclusive Pixel jobs used Blood 0.0.30, alternating languages over
seven rounds after warm-up. The [original kit](bench-nesting-before-pixel.jsonl)
(`rt106-depth`, `2c2b49850`) passed 19 of 22 medians. All three misses
were checks. The [bounded kit](bench-nesting-bounded-pixel.jsonl)
(`rt106-optdepth`, `1ba418086`) passed all 22. The jobs ran separately.

| Case | Original (ms) | Blood alongside original (ms) | Bounded (ms) | Blood alongside bounded (ms) |
| --- | ---: | ---: | ---: | ---: |
| Check body edit | 64.17 | 49.11 | 34.96 | 51.34 |
| Report type error | 48.40 | 40.99 | 31.99 | 41.72 |
| Check repair | 64.75 | 51.74 | 35.60 | 52.65 |
| Run deep input | 153.63 | 628.63 | 155.30 | 636.32 |

The run times include writing the edit, compiling and executing the
program. They do not measure scanner throughput in isolation.

### Editing a chain of 24 modules

Run `python3 bench-words.py "$KIT" --direct-check --workload pipeline --rounds 7 --gate`.
Each stage depends on its predecessor. Change the seed, rename its
function, repair the caller, then edit a multiplier halfway through
the chain. Introduce a type error, restore the last valid contents,
undo the multiplier edit and change the input. Each edit touches one
file. The unchanged case writes none. A reverse fold checks the final
answer independently of the forward calls. Invalid edits require
the expected diagnostic and exit code in both modes.

The [exclusive Pixel run](bench-pipeline-bounded-pixel.jsonl)
(`rt107-pipeline`) used the bounded compiler `1ba418086`, Blood
0.0.30 and Clang 19.1.7. All 18 command medians passed after a warm-up
and seven rounds with alternating language order. The highest
Rattle/Blood ratio was 0.847 for checking the type error. Repair
returns to a previously seen version and can reuse cached results.

| Edit | Rattle check (ms) | Blood check (ms) | Rattle run (ms) | Blood run (ms) |
| --- | ---: | ---: | ---: | ---: |
| Seed body | 37.68 | 47.24 | 156.61 | 615.13 |
| Middle multiplier | 38.19 | 55.19 | 155.95 | 617.76 |
| Type error | 35.55 | 41.96 | 93.87 | 141.55 |
| Repair | 3.49 | 20.12 | 37.69 | 73.58 |
| Undo | 37.86 | 51.41 | 154.72 | 551.74 |

### Peak memory and deeper edit workloads

Run memory measurements separately from the latency gate. On Linux,
`--rss` uses wait4 to record the child's peak resident set in KiB,
including the maximum among descendants it waited for. This is a
single-process high-water mark. It cannot measure simultaneous total
memory across processes. Output is captured in temporary files and
polling time is excluded from performance claims.

```bash
python3 bench-edits.py "$KIT" --direct-check --layout module --sizes 1 500 --rounds 3 --rss
```

The [Moto memory samples](bench-rss-moto.jsonl) (`rt95-scale`) contain
the 16 completed cases for the original compiler followed by the same
16 for the bounded build. The first edit check went from 20,832 to
21,604 KiB at one function and from 24,312 to 26,940 KiB at 500
functions (medians of three). Blood alongside the bounded build used
30,756 and 33,864 KiB. These measurements show a memory cost to the
faster checks.

The overall job failed. Blood 0.0.30 rejected the ungrouped 1,500-step
module and the 1,000- and 1,500-step single-file programs with
`nesting exceeds maximum resolve depth` at the binding of v509. No
ratio is available for these programs. The default generator still
reproduces them. With `--group-size 100` both languages instead call a
sequence of helpers in the entry file. Each helper passes its result
to the next, so the final output still depends on every step. A
201-step smoke run exercised a partial final group in both layouts.

The [grouped Moto samples](bench-groups-moto.jsonl) (`rt95-groups`)
contain 16 three-round memory cases each for original `2c2b49850`
and bounded `1ba418086`, then 32 seven-round latency cases for the
bounded compiler. Use a separate kit for each compiler and the same
direct driver. The latency run uses only the bounded kit.

```bash
python3 bench-edits.py "$KIT" --direct-check --layout module --sizes 1000 1500 --group-size 100 --rounds 3 --rss
python3 bench-edits.py "$KIT" --direct-check --layout both --sizes 1000 1500 --group-size 100 --rounds 7 --gate
```

All 32 latency medians passed against Blood 0.0.30. The largest ratio
was 0.508 for an unchanged 1,500-step module run. Editing that module
took 48.21 ms to check and 118.54 ms to run, versus 106.27 and 471.45 ms
for Blood. The corresponding edit check used 30,732 KiB originally,
33,332 KiB with snapshots and 36,368 KiB for Blood alongside snapshots.
Small sample counts and fixed compiler order limit memory comparisons.
For example, Blood's 1,500-step module run edit used 118,132 KiB in
the first pass and 74,360 KiB in the second. These are developer
workflows with reuse, not clean builds or isolated binary runtimes.

### First project use and module replacement

Run from this directory with Blood 0.0.30 and Clang 19 on PATH and a
kit containing the direct check driver. Python 3.10 or later is required.

```bash
python3 bench-projects.py "$KIT" --rounds 7 --gate
python3 bench-projects.py "$KIT" --rounds 7 --shared-home --gate
```

Each round starts a new project and private Rattle cache for each
workload and mode. Initial file creation and `blood new` are outside
the timer. The first check and first run use separate projects.
The default also resets HOME and the XDG cache, config and data
directories per language per round. The shared-home run retains these
across rounds within each workload and mode. Blood uses
`BLOOD_OFFLINE=1`. Installed libraries and the OS page cache remain
available. Results measure developer commands, including execution
for `run`. They exclude building either toolchain from scratch.

For words, invoice and fanout, measure the first command, repeat it,
delete a dependency, put it back with an unbound name, repair it
with a changed rate and repeat the repaired command. Both replacements
preserve the original byte count and modification time. Edits are
timed. Both errors must report the relevant name and return 1. Every
successful run must print the independent oracle's answer, which must
change after repair. The languages alternate order by round. Discard one
warm-up round and require each median ratio to be at most 1.10.

| Workpool run | Compiler | User cache | Passed | Highest Rattle/Blood median ratio |
| --- | --- | --- | ---: | ---: |
| [Axon rt97-standard](bench-projects-axon.jsonl) | 2c2b49850 | fresh | 36/36 | 0.961 |
| [Axon rt97-shared](bench-projects-shared-axon.jsonl) | 2c2b49850 | retained | 36/36 | 0.947 |
| [Moto rt97-release](bench-projects-moto.jsonl) | 1ba418086 | fresh | 36/36 | 0.874 |

All three maxima were invalid fanout module runs. The fresh-home
logs predate the explicit `shared_home` field. On Axon, the first
invoice run took 159.93 ms versus 3,760.42 ms with fresh homes and
163.95 ms versus 1,317.72 ms with retained homes. User cache state
strongly affects the comparison. Compare languages within a row.
The two compiler versions ran on different devices.

### Atomic editor saves and undo

Run `python3 bench-projects.py "$KIT" --shared-home --atomic --rounds 7 --gate`.
Each project starts with a valid module. Replace it by renaming a sibling
file over it, undo that edit, introduce an unbound name, repair it with
the edited version and repeat. All saves retain the original size and
mtime. The timer includes the save. Run mode checks the original answer
after undo and the new answer after repair. Both modes require the
expected error on the invalid edit.

Two exclusive Moto runs with compiler 2c2b49850 and Blood 0.0.30 passed
all 36 command medians each. The slowest relative case both times was
checking a fanout rollback. In [seven rounds](bench-projects-atomic-moto.jsonl)
Rattle took 24.84 ms against 23.70 ms (1.048×). In the
[eleven-round repeat](bench-projects-atomic-repeat-moto.jsonl) it took
24.97 ms against 23.87 ms (1.046×). These are same-device command
latencies for three generated projects with retained user caches.

### Atomic saves in deep dependencies and nested input

Run `python3 bench-projects.py "$KIT" --shared-home --atomic --workload pipeline --rounds 7 --gate`
and repeat with `--workload nesting`. These cases change the seed in
the first of 24 stages or the weight in the delimiter scanner. Each
round uses a fresh project and retains the language's user cache.
Each replacement preserves byte count and mtime. The harness checks
the original result after rollback, an unbound name diagnostic on
the broken edit, and the updated result after repair.

The [exclusive Pixel run](bench-atomic-chain-scanner-pixel.jsonl)
(`rt109-projects`) used bounded compiler `1ba418086` and Blood 0.0.30.
All 24 paired medians passed the 1.10 threshold. Check mode was
slower for Rattle on rollback and repair for both projects. The
largest ratio was 1.042 on the chain repair.

| Edit | Rattle check (ms) | Blood check (ms) | Rattle run (ms) | Blood run (ms) |
| --- | ---: | ---: | ---: | ---: |
| Chain rollback | 38.65 | 37.13 | 155.37 | 521.04 |
| Chain repair | 38.66 | 37.12 | 157.82 | 526.40 |
| Scanner rollback | 35.69 | 35.56 | 155.51 | 509.64 |
| Scanner repair | 36.04 | 35.20 | 156.92 | 517.60 |

### Deleting and restoring a dependency

Run the two commands above without `--atomic`. The harness deletes the
seed or weight module and requires a missing dependency diagnostic.
It then recreates that module with an unbound name, checks the new
diagnostic and repairs the source while retaining the original mtime.
Run mode must print the updated answer after repair and on repeat.

The [exclusive Axon run](bench-delete-chain-scanner-axon.jsonl)
(`rt110-restore`) used bounded compiler `1ba418086` and Blood 0.0.30.
All 24 medians passed in seven measured rounds. The closest case
was reporting the invalid replacement in chain run mode at 98.37 ms
for Rattle and 112.32 ms for Blood (0.876×). Missing dependency
latency measures a failing command. It does not measure compiler
throughput or the speed of a successful application.

| Case | Rattle check (ms) | Blood check (ms) | Rattle run (ms) | Blood run (ms) |
| --- | ---: | ---: | ---: | ---: |
| Chain missing | 38.84 | 1193.80 | 67.59 | 1184.53 |
| Chain repaired | 37.58 | 54.96 | 175.49 | 713.44 |
| Scanner missing | 37.64 | 1180.71 | 72.75 | 1175.15 |
| Scanner repaired | 36.66 | 47.37 | 171.56 | 728.74 |

## Standalone compiler

A guarded `rattle-compiler.elf` runs directly on Linux. The standalone kit
has no `rattle-host`, LLVM executable or shared-library dependency for code
generation. The same ELF can also run under the matching AnTT host in a
separate proof kit. Older host-only images must stay non-executable.

The direct entry scans the environment and clears X27 at its terminating
null pointer. The hosted entry skips this scan with X27 pointing at the
AnTT function table. A direct request reaching an AnTT import exits with
status 125. Argument and input validation can fail earlier. Use a hosted
kit for Rattle source proofs, including `--prove-source`. The independent
machine checker can check the supported outputs of either compiler.

To reproduce the standalone compiler, unpack the matching source archive
alongside the direct kit. Run from their parent directory.

```sh
l=rattle-rebuild/port-macos/linux-arm64
k=direct-cli
python3 "$l/cli-build.py" --standalone "$k/rattle-compiler.elf" rebuilt \
  --generations 1 --optimize-compiler -j 3
cmp "$k/rattle-compiler.elf" rebuilt/rattle-compiler.elf
python3 "$l/test-cli.py" rebuilt
python3 "$l/install-cli.py" --standalone --optimize rebuilt rebuilt next-cli
next-cli/compile-native.sh --strict next-cli/chains.rt arithmetic
./arithmetic 11 5
```

After reproducing an identical standalone compiler, replace `--optimize`
on the installation command with `--reuse-optimized "$k"` to reuse the
seed kit's seven prepared application library objects. This requires a
trusted kit. Before publication the installer regenerates both complete
manifests from the new compiler, its MIR and the copied objects. A
mismatch fails the installation. Use `--optimize` to prepare a changed
compiler from scratch. The compiler's own `support/` objects have
different dependency lists and are unsuitable for this shortcut.

Omit `--generations 1` for a second generation with a byte-for-byte
comparison of all intermediates. Use `--compact` for smaller workers.
The driver checks the startup words, pinned ABI, reachable imports and
guarded transfers before running the seed or promoting a new compiler.
These checks assume trusted builds. They do not authenticate a download.
To migrate from a legacy CLI seed, first use hosted mode to build a new
linker, then use that linker to build a guarded image. Install this last
stage with `--standalone`. A compiler's startup and stubs come from the
linker used to build it.

## Direct two-word Linux linking

The self-built CLI supports `build --unproved -O3 --no-fallback --word-entry NAME`
for independent checking. This asks the Rattle linker for a fixed, complete
Linux executable image from a single reachable, relocation-free function.
For a caller and one local leaf use `--word-entry CALLER,HELPER` or
`compile-native.sh --word-call CALLER HELPER FILE.rt OUTPUT`. The
`verified_call.py build --compact` driver proves this second form, including
the nested return and the 24-byte data frame. For a leaf use
`verified.py build --compact`. Both forms take two u64 inputs and return
one u64 result. The compiler writes its candidate as data. The checker
validates the program before publishing an executable. Use a hosted kit
for the additional Rattle source proof via `--prove-source`. See [NATIVE.md](NATIVE.md)
for the exact protocol, supported source grammar and remaining assumptions.

## Reproduce the compiler

Use the repository root on the seed machine. Install the musl Rust target
for the pinned AnTT toolchain, and prepare the baseline `linux-seed`
once following [NATIVE.md](NATIVE.md). The CLI overlay needs the checkout's
logic sources, including the generated libraries. The script requires every
stated library when it builds the two sets of logic hashes.

```sh
l=port-macos/linux-arm64
(cd port-macos/antt-link && rustup target add aarch64-unknown-linux-musl)
python3 "$l/build_host.py" ../linux-host
python3 "$l/native-layer.py" --cli ../linux-cli
```

Transfer the staged tree, host and seed to sibling paths on ARM64 Linux.
In the staged tree, start from the original stage-zero seed and use a
fresh output directory. Allow several GiB of free storage for two sets of
objects and interfaces.

```sh
l=port-macos/linux-arm64
bash ../linux-seed/link.sh --native
python3 "$l/cli-build.py" ../linux-seed/frontend ../linux-host ../built \
  --bootstrap --library-bodies
python3 "$l/test-cli.py" ../built
```

The first generation builds the freestanding linker and the Rattle CLI
from the same set of crate outputs. The next generation uses the CLI
for all Rattle compilation and linking. The driver compares every
interface, layout, object and CLI image byte for byte. To start directly
from the built CLI, pass `../built/rattle-host` as the seed and omit
`--bootstrap`. Hosted mode keeps the Rust AnTT host fixed. The standalone
round trip above omits it entirely. Identical generations can reproduce the same bug.

Use `--compact` to compress the intermediate files of the previous
generation while the next compiler builds. The driver keeps the seed
image runnable and compares every decompressed byte in 256 KiB chunks.
Only intermediate generations are compressed. This trades CPU time for
disk space on smaller workers.

For parallel builds add `-j 3` to `cli-build.py` on a machine with
capacity for three separate compiler processes. The default is one.
Each process is single-threaded. The build launches a dependent crate
only after its inputs succeed and preserves the serial link order.
Run `python3 "$l/test-schedule.py"` for the scheduler regression tests.

With `--optimize-compiler`, the same limit applies to MIR generation and
O3 object production. Each optimizer waits for its own MIR and all of its
transitive input MIR. It can run alongside an optimizer for a dependency,
which reads the same files. Allow memory for each concurrent process,
especially when compiling the standard library and types. Use `-j 1`
when working within a single optimizer's memory budget.

For a faster compiler, replace `--optimize-compiler` with one of the
wider profiles:
- `--optimize-backend`: MIR, backend and linker dependencies (36 crates).
- `--optimize-optimizer`: adds hot optimizer, encoder and frontend crates (73 crates).
- `--optimize-full`: adds the entire `-O3` middle-end and backend pipeline (137 crates).
- `--optimize-all`: optimizes all 192 non-prover compiler crates (`objects` and `cli`).
- `--optimize-everything`: optimizes all 211 compiler crates (including `assembled`, `prover`, and `rattle` CLI).

These cost additional rebuild time and temporary disk space. On exclusive
`pixel` (`rt74-bench-211-pixel`, direct `rattle build`), `--optimize-everything`
beat `rustc 1.100.1` musl on both compile speed and runtime across all three
workloads (`rate`: 336.53 vs 522.00 ms build, 80.04 vs 131.82 ms run; `term`:
513.38 vs 552.19 ms build, 176.44 vs 331.69 ms run; `budget`: 506.29 vs 506.66
ms build, 149.69 vs 190.72 ms run), while reproducing all 1,057 compiler
outputs byte-for-byte in 4m 15s on `moto` (20.8 MB standalone kit). Calling
`compile-native.sh --strict` adds 183–191 ms for per-run `sha256sum` manifest
verification of the compiler binary, MIR, and library objects. Match the
original profile when comparing the compiler ELF or its intermediates. None of
these options change the optimization flags of applications.

For a compiler that itself uses the optimized library, add
`--optimize-library` to the `cli-build.py` command. Each generation
builds its own baseline compiler and optimizes its own library MIR,
then relinks the compiler. The comparison also covers the bootstrap
image, MIR, optimized objects and manifests. The bootstrap subdirectory
retains the compiler that produced those objects.

Run the following from the original repository on Linux ARM64, with the
paths adjusted to point at the build and a native AnTT checker. The
installer copies third-party notices from this checkout.

```sh
l=port-macos/linux-arm64
python3 "$l/install-cli.py" ../built ../built ../rattle-linux-cli
python3 "$l/prove-witness.py" ../built/rattle-host rattle --target aarch64-linux
python3 "$l/verify-cli.py" ../built/rattle-host rattle ../built ./antt-linux ../certified
```

Pass `--optimize` to `install-cli.py` to build seven optimized library
objects once during installation. This costs extra time and disk space.
The resulting kit supports `./compile-native.sh --separate chains.rt arithmetic`
and `./compile-native.sh --mixed witness.rt add`. The first optimizes the
application and the second uses baseline application code. Both check the
compiler, any paired image, MIR and library object manifests before reusing the
library. For single-process application optimization use
`./compile-native.sh --strict chains.rt arithmetic`. The wrapper checks
the manifests and all seven `.rts` links, then requests
`-O3 --no-fallback` for the application. Prebuilt library objects retain
their original compilation settings. The checks detect accidental
mismatches. The installed kit must be trusted.

With the separate checker unpacked alongside the optimized CLI kit, run
the following from their parent directory to produce an independently
checked program for each named function.

```sh
l=leaf-check/port-macos/linux-arm64
k=rattle-linux-cli
bash "$l/compile-leaves.sh" --strict --unique "$k" leaf-check/antt-linux "$k/chains.rt" bundle
python3 "$l/exit-image.py" leaf-check/antt-linux bundle/chains.rt bundle/program bundle/images --unique --replay
```

These commands check the linked functions and the standalone programs.
The `verify-cli.py` command above also checks the source with Rattle.

To bundle the native source checks as well, run
`python3 "$l/pack-validation.py" ./antt-linux checker.tar.xz --source`
from a checkout with the generated logic. Unpack it next to the optimized
CLI kit. The following command needs no checkout or previously checked
core contracts. The host needs a linker build ID and access to
`/proc/self/exe` so that AnTT can recognize contracts across processes.
Rebuild older hosts with `build_host.py` and reinstall the kit if the ID
is missing. Reserve at least 3 GiB RAM and allow time for the full core
check. The driver also checks both the host and the separately mapped
compiler image for changes between steps. Keep the kit unchanged for
the entire run.

```sh
k=rattle-linux-cli
python3 leaf-check/port-macos/linux-arm64/verify-cli.py --strict \
  "$k/rattle-host" leaf-check/rattle "$k" leaf-check/antt-linux certified
(cd certified && sha256sum --quiet -c SHA256SUMS)
```

The `verify-cli.py` command starts with empty proof and output directories. It checks
Linux logic, core contracts, three example crates without the I/O driver,
and eight changed expressions that must fail. It compiles the same examples
including their I/O drivers, validates eight optimized leaf functions and
generates standalone Linux executables with checked file bytes, the
complete linked function including its return, an eight-byte stdout
result and postconditions that uniquely determine it. The source and machine checks share the same source files.
They rely on the small expression and contract parser, the machine model,
AnTT, Linux loading and the syscall ABI. See [NATIVE.md](NATIVE.md) for
the input and exit protocol. The original I/O drivers, arbitrary programs,
optimization passes and compiler executable have no general correctness proof.

## Rebuild from the source archive on ARM64 Linux

To include the bounded developer checks described above, use
`python3 port-macos/linux-arm64/pack-rebuild.py --bounded-checks rebuild.tar.xz`
on the seed checkout. This applies both staging scripts inside the
temporary source tree. Skip the separate snapshot and discard steps
when building from this archive. The option changes the compiler
sources, so rebuild the compiler before benchmarking. It leaves the
normal archive path unchanged.

Workpool `rt105-packcheck` compared both packer modes starting from
an already staged Linux tree. The default archive matched all 4,842
input files. The opt-in archive had the same paths and changed only
`cli/src/steps.rt` and `driver/files/src/disk.rt` under `rattle/compiler`.
This comparison did not rerun the seed checkout's native staging.

On a seed checkout with the generated logic, `python3 port-macos/linux-arm64/pack-rebuild.py rebuild.tar.xz`
stages the CLI and packs its Rattle source dependencies. Unpack this next
to a matching self-built kit. The following round trip only needs Linux
ARM64, Python 3, Bash and standard Unix utilities. It requires no network,
Rust compiler, LLVM, C compiler or assembler. The kit provides the fixed
native AnTT host and a seed compiler.

```sh
l=rattle-rebuild/port-macos/linux-arm64
k=rattle-linux-cli
python3 "$l/test-schedule.py"
python3 "$l/cli-build.py" "$k/rattle-host" "$k" rebuilt --generations 1 --optimize-library -j 2
cmp "$k/rattle-compiler.elf" rebuilt/rattle-compiler.elf
python3 "$l/test-cli.py" rebuilt
python3 "$l/install-cli.py" rebuilt rebuilt new-kit --optimize
new-kit/compile-native.sh --strict new-kit/witness.rt add
./add 11 5
```

The new kit can seed another rebuild. It includes the matching AnTT
host, library and license notices. The last command should print `16`.
Use the matching `--optimize-library` seed for the image comparison.
Omit `--generations 1` to compare all intermediate artifacts between two
fresh generations. The archive includes the generated entry instructions
and logic hashes. It reproduces the compiler from those staged inputs.
Editing an upstream overlay or changing the logic requires restaging.

### Optimize shared compiler crates

With a full CLI seed, replace `--optimize-library` with `--optimize-compiler`
to rebuild the seven libraries and the dependency closure of encoding,
object, parallel, syntax and types at O3. This supplies the transitive MIR
needed for each object. It preserves the original link order and keeps
`baseline.elf` for comparison. An error during optimization stops the build.
The Rattle object command can still fall back internally, so this option
does not certify that every function was optimized. Use the same mode for
both generations. The freestanding `--bootstrap` seed cannot do this link.

## LLVM-built CLI for development

An optional stage zero can link Rattle and the AnTT shims into one
GNU/Linux executable. It needs glibc at run time and uses LLVM to build
the compiler. Its application backend remains Rattle. This is a separate
build path from the self-hosting comparison above.

On the seed machine, prepare the `--cli` tree as above and run

```sh
(cd port-macos/antt-link && rustup target add aarch64-unknown-linux-gnu)
python3 port-macos/linux-arm64/build_host.py --static-shims ../linux-shims
```

Copy the shims directory next to the staged tree. Inside that tree on
ARM64 Linux use a linked seed with the native target, Rust and LLVM 19.
Allow several GiB for temporary files and the static archive.

```sh
l=port-macos/linux-arm64
rustc --edition=2024 -O port-macos/rattle-arm64/src/main.rs -o translator
python3 "$l/llvm-seed.py" emit --cli ../linux-seed/frontend ./translator modules
python3 "$l/llvm-seed.py" -j 2 link modules ../llvm-cli --shims ../linux-shims/libantt_link.a
```

From the original checkout with the matching library built above, run

```sh
l=port-macos/linux-arm64
python3 "$l/install-cli.py" --llvm --optimize ../llvm-cli ../built ../fast-cli
python3 "$l/test-cli.py" ../fast-cli
../fast-cli/compile-native.sh --strict "$l/chains.rt" arithmetic
./arithmetic 11 5
```

The installer makes `rattle-host` and `front` point to `llvm-cli`.
Keep this layout separate from kits with a sibling compiler ELF. The
proof driver checks the SHA-256 of the entire linked executable across
steps. Its build ID identifies the AnTT process for loading contracts.

## Host boundary

The static musl host maps its sibling `rattle-compiler.elf` and supplies
a separate virtual Rattle stack in X4. The real stack and initial thread
TLS remain available to Rust. X27 holds the generated AnTT function table
and X28 the Linux syscall adapter. The linker requires the exact ordered
table and appends it to the image. The host checks that trailer before
entry. This detects accidental mismatches. It does not authenticate code.
Do not execute the compiler image directly or mix files from different
builds. The installed binaries and generated programs are experimental.
