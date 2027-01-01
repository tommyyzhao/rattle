# Freestanding Rattle on Linux ARM64

The experimental compiler implements interface, bodies, baseline object and
unproved link steps. Its assembler, ELF linker and application runtime are
built from Rattle sources. It supports little-endian Linux AArch64 with
4 KiB or 16 KiB pages. The entry stub exits with status 126 on other page
sizes. Use trusted inputs. For the separate single-threaded compiler
with the AnTT host and source proof steps, see [CLI.md](CLI.md).
The optional optimizer is experimental and uses a separate kit.

## Use a binary kit

Extract the archive on an ARM64 Linux system with Bash and GNU coreutils.

```sh
tar xf rattle-linux.tar.xz
rattle-linux/compile-native.sh hello.rt hello
./hello
```

The driver uses a 64 MiB stack limit. It builds and links in a temporary
directory beside the output and installs the executable only on success.
The kit contains the compiler, seven standard library objects, four
interfaces, driver and notices. The compiler has no ELF interpreter or
dynamic library dependency. Application builds need no Rust, LLVM or C
compiler. Each executable contains a small Linux syscall adapter. Only the
calls listed in [bundle.rt](bundle.rt) and the internal runtime calls are
supported. Errors are reported if unsupported calls remain after pruning.

## Bootstrap once

Run from the repository root on the seed Mac with the Apple Silicon
Rattle seed in `$RATTLE`, stable Rust and Clang. Choose fresh destinations
outside the source tree. The layer copies the compiler's dependency
closure and overlays the ARM64 assembler, baseline generator and linker
in that private copy. The seed still targets x86 Linux when it emits MIR.
The translator and Clang produce the stage-zero AArch64 objects. Clang
also assembles the position-independent [entry stub](entry.S) once.
The bootstrap rejects relocations in that stub.

```sh
l=port-macos/linux-arm64
python3 "$l/native-layer.py" ../linux-tree
python3 "../linux-tree/$l/bootstrap.py" --native "$RATTLE" ../linux-seed
COPYFILE_DISABLE=1 tar -czf ../start.tar.gz -C .. linux-seed \
    -C "$PWD/../linux-tree" rattle port-macos/seed port-macos/linux-arm64
```

Transfer `start.tar.gz` to an empty Linux worker directory and run

```sh
tar xf start.tar.gz
l=port-macos/linux-arm64
bash linux-seed/link.sh --native
python3 "$l/native-build.py" linux-seed/frontend out
python3 "$l/test-native-elf.py" out/stage2/front
```

Only the initial link requires a C toolchain. The Python driver uses
Python 3.9+ and `cmp`. It builds the whole compiler twice using the
same staged sources, compares all interfaces, layout files, objects
and binaries, and runs filesystem, heap, thread and atomic probes.
`--smoke` builds just the library and probes. `--generations 1` stops
after building and testing the first compiler. `--split` separates the
interface and object steps to check the combined session. Use new output
directories for every run. Reserve at least 800 MiB RAM, a 64 MiB hard
stack limit and 1 GiB disk per rebuild. A thermally constrained phone
can take tens of minutes.

To repeat the rebuild with no C compiler or bootstrap binaries present,
pass `out/stage2/front` as the seed and choose a new destination.
The assignment of the target to compiler roots is local to the build.
The driver does not change application sources. The reference build
retains the four-word constant sequence and the indirect transfer
templates. For that experiment add `--reference` to `native-layer.py`
and use distinct directories for every subsequent step.

## Optional optimizing compiler

Keep the same baseline seed. On the seed Mac, stage a second tree with
`python3 port-macos/linux-arm64/native-layer.py --optimizer ../linux-opt`.
Transfer this staged source tree with the original `linux-seed` instead
of the baseline tree. The same Linux bootstrap and packaging commands
produce a larger compiler with the optimization passes and a `mir`
directory containing the seven standard library crates' bodies.

```sh
l=port-macos/linux-arm64
rattle-linux/compile-native.sh --release "$l/witness.rt" witness
python3 "$l/witness.py" --release witness
python3 "$l/test.py" rattle-linux /path/to/rust-references --native --release
```

This path checks the versions of all input bodies, joins the program
reachable from main and foreign crossings, and runs the O3 object step
before linking one object. Each compilation runs in a fresh process
with one optimizer worker. The optimizer reserves several GiB of
virtual address space for sparse tables. Pages become resident as they
are used. The driver prints counts of retries and fallbacks. A function
can still fall back to baseline code. The allocator reserves X28 for
the syscall adapter. Flag updates use X29 as scratch and require no
FlagM extension. Atomic swap, fetch-add and compare-exchange use
acquire/release exclusive loops in both generators. See the
[flag checks](../../rattle/compiler/backend/arm64/model/tests/flags/README.md)
for the scope of the proof. The exclusive loops have runtime tests.

### Optional LLVM bootstrap on Linux

To accelerate repeated builds, an ARM64 Linux worker can compile the
optimizer frontend itself with LLVM. The resulting `front` needs the
worker's C runtime. It still uses the Rattle backend to produce the
application. This is an alternative seed for development and differential
tests. The self-hosting check above uses a Rattle-built compiler for the
second generation.

Use the staged `--optimizer` source tree and the linked `linux-seed` from
above. From that tree, run the following with Rust, a C toolchain and
LLVM 19 (`opt` and `llc` on PATH). Use new destinations. The two phases
can run on different ARM64 Linux machines. The intermediate LLVM files
are large, so allow at least 1 GiB of temporary space and start with one
job on memory-constrained workers.

```sh
l=port-macos/linux-arm64
rustc --edition=2024 -O port-macos/rattle-arm64/src/main.rs -o translator
python3 "$l/llvm-seed.py" -j 2 emit ../linux-seed/frontend ./translator modules
python3 "$l/llvm-seed.py" -j 2 link modules llvm-front
python3 "$l/native-build.py" ./llvm-front rebuilt --generations 1
```

For paired benchmarks, copy the matching optimizer kit **before** library
preparation, and install the new seed in the copy. Run the benchmark from
a checkout containing the example source files. It requires identical
application bytes before it checks the outputs of either executable.

```sh
cp -a rattle-linux fast
install -m 755 llvm-front fast/front
python3 "$l/bench.py" fast --native --release --skip-cache --rust-musl --compare-native rattle-linux --build-trials 3
```

The three rounds rotate which compiler runs first. Each build starts in a
new process with its output removed. Libraries and the OS page cache can
remain warm. The report includes all build samples and their medians.

The bootstrap compiles the ARM64 encoder (`x64_encode` in the staged
manifest), vectorizer and simplifier with `--lossy-casts`, as in a normal
application build. Those crates depend on low-bit conversions. For
example, widening the signed low 32 bits of 4294967248 must give −48.
The setting applies only to those compiler crates. All source proof
steps continue to reject the flag. Regenerate both compilers and their
optimized libraries together when changing these settings.

### Reuse optimized standard library objects

For many edits to an application, a kit owner can optimize the seven
library crates once and then compile the application separately. This
costs several minutes of preparation on a phone. It can change code size
and runtime. Use a writable copy of the optimizer kit.

```sh
rattle-linux/prepare-library.sh rattle-linux
rattle-linux/compile-native.sh --separate hello.rt hello
python3 "$l/test.py" rattle-linux /path/to/rust-references --native --separate
```

The preparation script publishes the `optimized` directory after all
seven compiles succeed. It refuses to replace an existing directory.
Separate builds check compiler, input and object hashes and the linker
checks the dependencies recorded in each object. Use a fresh kit when
upgrading. The baseline library objects lack the full MIR version records
needed for cross-crate inlining.

For a faster edit cycle, `--mixed` links a baseline application against
the same prepared optimized library. It skips application optimization
and can run much slower than `--release`, especially for tight loops.
The library checksum and linker version checks still apply. Kits that
already contain `optimized/` can use both modes immediately.

### Rebuild the compiler with the optimized library

For a full optimizer tree, pass `--optimize-library` to `native-build.py`.
Each generation first links a bootstrap compiler from its own 193 objects,
optimizes the library from its own MIR, and relinks the compiler with the
seven resulting objects. The second generation uses the first relinked
compiler as its seed. The fixed-point comparison includes both compiler
binaries, all optimized objects and the two sets of input checksums.
This costs an additional library build per generation. The resulting
stage can be packaged directly with `pack.sh --native`. Its compiler and
prepared library share the same interfaces as the bootstrap compiler.

### Repeated release builds

Set `RATTLE_OBJECT_CACHE` to a private, trusted directory to reuse the
optimized object when the compiler, options and every MIR input match.
This option requires Python 3.9+. It runs source checks and the linker
every time. The `--release` and `--separate` modes use different entries.
A hit skips optimization and replays its notes.
A miss copies the compiler and MIR into a temporary directory for the
duration of the build. Each crate name has one cached release entry.

```sh
RATTLE_OBJECT_CACHE="$HOME/.cache/rattle-native" \
    rattle-linux/compile-native.sh --release hello.rt hello
python3 "$l/test-native-cache.py" rattle-linux
```

## Package and test

In a complete checkout with the matching notices, use the stage directory
to create a new archive. The source-only worker tree omits notices.

```sh
l=port-macos/linux-arm64
bash "$l/pack.sh" --native /path/to/out/stage2 native-linux.tar.gz
gzip -cd native-linux.tar.gz | xz -T1 -3 > rattle-linux.tar.xz
tar xf rattle-linux.tar.xz
python3 "$l/test.py" rattle-linux /path/to/rust-references --native
python3 "$l/bench.py" rattle-linux --refs /path/to/rust-references --native
# With native rustc and its aarch64-unknown-linux-musl target installed
python3 "$l/bench.py" rattle-linux --rust-musl --native --release --skip-cache
# With a hosted CLI installed using --optimize
python3 "$l/bench.py" rattle-linux-cli --rust-musl --native --strict
rattle-linux/compile-native.sh "$l/witness.rt" witness
python3 "$l/witness.py" witness
```

The replay suite uses the Rust references described in [README.md](README.md)
and independent corpus oracles. Source paths can occur in diagnostics
embedded in code. Use consistent absolute input paths for byte comparisons.

## Translation validation for u64 leaves

The optional validator reads a restricted Rattle source prefix and
the matching function symbols in the final ELF. For each expression,
it generates an AnTT theorem over an arbitrary starting machine. It
models wrapping arithmetic after every operation, including when the
optimizer fuses a multiply and an add into one MADD instruction. It
checks instruction fetch, decoding and predictability at every step,
the return value, return address, stack pop, preserved registers and
unchanged memory. A second theorem starts at an arbitrary PC in existing
memory, given the same sequence of fetched words. It rejects unsupported
syntax and failed proofs.

On the build host install the Linux musl standard library for the
toolchain pinned in `antt/rust-toolchain.toml`, then cross-build the
offline checker. The executable uses the repository's Rust AnTT CLI
with the system allocator. The compiler does not build this checker.

```sh
l=port-macos/linux-arm64
(cd antt && rustup target add aarch64-unknown-linux-musl)
bash "$l/build-checker.sh" antt-linux
python3 "$l/pack-validation.py" antt-linux validation.tar.xz
```

On ARM64 Linux extract the validation bundle and change into `leaf-check`.
Extract the optimizer kit there, then run

```sh
l=port-macos/linux-arm64
bash "$l/compile-leaves.sh" rattle-linux ./antt-linux "$l/chains.rt" certified
./certified/program 11 5
python3 "$l/validate-leaves.py" ./antt-linux certified/chains.rt certified/program
```

The output directory appears only after validation. It contains the
exact source, executable and generated `Validated.antt` with both
SHA-256 digests. To replay, regenerate the theorem from the source
and executable as above. Use a writable checkout for the temporary
project. For mutation controls, compile `wordmath.rt` the same way and
pass the checker and that executable to `test-leaves.py`.

Each leaf must be a public, non-inlined function of two u64 arguments
named `a` and `b`. The model accepts at most sixteen chained wrapping
adds, subtracts or multiplies by either argument, or one unsigned
less-than selection of two arguments. It accepts straight-line leaves
of at most 64 words. The trusted Python reader translates this syntax
to [the model](../../rattle/compiler/backend/arm64/model/tests/flags/src/Translation.antt)
and looks up ELF symbols. It ignores contract annotations. It does
not establish that the source typechecks in isolation or check the
unconfined main, other functions, the loader or exception behavior.
The claim assumes the indicated entry convention, a readable return
slot and a loaded, executable symbol at the indicated virtual address.

Direct validation now emits three declarations per optimized symbol.
`leaf_N` executes decoded words at the symbol address. `placed_N`
replays them from memory given individual fetch premises. `loaded_N`
copies the corresponding raw ELF bytes into an otherwise arbitrary
machine at the symbol address, sets the PC and discharges those premises
by little-endian reduction. It also proves that X27, which may point at
the host dispatch table, is preserved on return. The ELF reader still
selects the symbol and byte interval. Each overlay covers one function.
The verified build, replay, batch and equivalence paths also check
`delivered_0` at the leaf address in the final executable. For a nested
call this covers the inner helper. The wrapper and its call are checked
in the program theorem. The leaf theorem stops at return.
Full bundles additionally check `loaded_0` against the compiler's
reference PIE. Compact bundles have only the delivered image.

The additional `host_frame` theorem starts with an arbitrary machine
and payload. At each modeled syscall it requires a successful trace
and equality with the initial X27, X28, stack pointer and vector
register file. It checks the read, the write after a 16-byte read,
exit 0 after an eight-byte write, exit 126 for any other wrapped write
count and exit 125 for any other wrapped read count. A failed trace
cannot pass via the fallback state used to compute the next step.
This includes the wrapper and the nested call on the way to write.
It allows temporary changes between observations and assumes the
model's syscall return convention. It does not prove Linux behavior
or preservation throughout the compiler itself.

Run `python3 test-delivered.py "$KIT"` with the Linux validation kit.
[The Moto controls](delivered-moto.log) check all four layouts. With
the original instruction premises fixed, a one-byte change in either
reference image fails at `loaded_0`. Changing the delivered leaf in any
of the four layouts fails at `delivered_0`.

[The Pixel run](host-frame-pixel.log) (`rt99-boundaries`) changes a
MOVZ destination at each of the five boundaries in turn. It updates
both the file words and the corresponding trace in `host_frame`,
leaving the functional theorem untouched. Each X27 or X28 overwrite
fails in `host_frame`. The matching X26 edits pass that same frame
check. These controls test register preservation in isolation. The
modified instructions can change syscall arguments and the test
never executes the altered files.

On Pixel, [the wordmath controls](loaded-wordmath-pixel.log)
(`rt97-controls`) rejected a byte mismatch with the decoded words
held fixed. They also rejected an inserted MOVZ X27,#1 before the
subtraction, at the new theorem. The [archive replay](loaded-replay-pixel.log)
(`rt97-archives`) checked eight leaves from three optimized applications,
both saved formats, the associated process proofs and negative controls.
The optimizer reported a baseline fallback for a library helper. The
claims apply to the checked symbols only.

### Small standalone executables

After validating a normal linked program, extract the optimized arithmetic
of each leaf into its own static Linux executable. For example, starting
from the `certified` directory produced above, run

```sh
python3 "$l/exit-image.py" ./antt-linux certified/chains.rt certified/program images
python3 "$l/exit-image.py" ./antt-linux certified/chains.rt certified/program images --replay
python3 -c 'import struct,sys; sys.stdout.buffer.write(struct.pack("<QQ",11,5))' | ./images/next_product
echo "$?"  # 66
```

The adapter replaces the virtual return pop and RET with a Linux exit.
It issues one read from stdin for two little-endian u64 values. On a
complete read it passes the full result in X0 to exit. The shell sees
only the low eight bits. Any other read result, including an error,
requests exit status 125, which can also be a valid result. This is a
one-record test protocol. It does not retry short reads.

Three generated trace theorems check execution from entry to the read
syscall, then from the return PC to exit for complete and incomplete
reads. They check every fetch and branch, allow only the two input loads
as data accesses, and check the syscall instruction and argument registers.
A fourth theorem checks the entire file against a fixed ELF64 layout and
discharges the instruction premises from the mapped file bytes. It
quantifies over arbitrary input memory. The checker assumes a Linux ELF
loader and the syscall ABI, including the read writing the requested
buffer, returning a count in X0 and resuming at the next instruction.
The Python code validates a fixed ELF header and translates the expression.
To require all checks before publication in one command, use

```sh
bash "$l/compile-leaves.sh" --images rattle-linux ./antt-linux "$l/chains.rt" bundle
```

The additional programs and proof are in `bundle/images`. To run the
differential tests, generate images from the three matching linked
programs under `images/witness`, `images/wordmath` and `images/chains`.
Run `python3 "$l/test-exit-image.py" images --checker ./antt-linux`.
It checks the low exit byte, all truncated input lengths, five instruction
mutations, an incorrect ELF entry point and three false postconditions.

Use `compile-leaves.sh --contracts` to require the supported source
postconditions as part of each executable's file theorem. On the complete
read path, the theorem equates the value passed to exit with the modeled
expression on the two input words and proves the postconditions on that
same value. The parser accepts the modular arithmetic and min/max
contracts used in the three example files. It rejects other clauses.
The short read path still requires exit 125. Use `exit-image.py --replay
--contracts` to replay those proofs. Plain `--images` checks the expression
without making a claim about any `ensures` clause.

Use `compile-leaves.sh --compose` to add a fifth theorem for each file.
[Read.antt](../../rattle/compiler/backend/arm64/model/tests/flags/src/Read.antt)
takes the destination, count and PC directly from the state at the first
SVC. It writes an arbitrary payload into the requested buffer, preserves
memory outside it and resumes at PC + 4 with the return count in X0.
The theorem proves the read request and both continuations together. It
relates X0 at the success exit to the two little-endian words of the
payload and checks the postconditions on that result. For a short read
or error, every byte in the requested buffer may be arbitrary and the
exit argument must still be 125. The kernel itself is outside the model.
To replay these proofs, pass `--replay --compose` to `exit-image.py`.

### Check the native linker's complete output

Use a self-built kit that lists `--word-entry` in `rattle --help`.
The original LLVM seed predates this option. With the matching
checker, run the following from the directory containing both kits.

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified.py" build --native-link --prove-source "$l/offset.rt" result
python3 -Es "$l/verified.py" check --exact-source "$l/offset.rt" result
python3 -Es "$l/test-native-link.py" rattle-linux-cli
```

The first command starts with the source prover. It then compiles the
same source twice with strict application optimization. One link emits
the ordinary PIE used to validate the symbol and ABI. The other emits
the entire standalone ELF directly from the reachable Rattle object.
The word linker selects a function symbol, excludes helper entries and
rejects relocations. It writes a non-executable file. The independent
checker requires exact equality to the expected ELF from the ordinary
link and proves the whole file, source declaration, fetched instructions,
write and exits. The builder rechecks the candidate after proof and
publishes a fresh copy of the checked bytes by directory rename. It
never makes the candidate itself executable. A separate theorem decodes the eight actual buffer bytes
in little-endian order and proves equality to the full source value. This
observation is regenerated on every exact-source check, including older
bundles. A size check and a matching return sequence alone cannot
establish the signature or correctness of a function.

`--native-link` implies exact source binding. Without `--prove-source`,
the machine proof still checks that binding and the unique postcondition,
but the separate Rattle source prover does not run. Batch builds also
accept `--native-link`. Replay works with the same five-file bundles
and does not attest which compiler originally emitted the bytes.
The theorem covers `program`. The ordinary PIE's argument parsing,
formatting and other driver code remain outside it.

### Deploy the source and ELF alone

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified.py" build --compact --prove-source "$l/offset.rt" small
python3 -Es "$l/verified.py" check --compact "$l/offset.rt" small
```

For a single function, `--compact` invokes the native word linker once
and keeps only `function.rt` and `program`. The checker extracts the
function at its real address in the executable and independently rebuilds
the exact header and wrapper. It regenerates the ABI, instruction fetch,
source, execution and decoded-output proofs from those two files. Pass
a trusted original source to replay. Replay runs neither the compiler
nor the program. These proofs concern the delivered bytes. To additionally
compare with an ordinary optimized PIE and retain the proof text, use
`--native-link` instead. The separate Rattle source prover runs during
a build only when `--prove-source` is given.

Use `python3 -Es "$l/test-compact.py" PARENT --kit rattle-linux-cli` with
the full 15-program test directory to check compact replay and mutations.

### Batch compact machine proofs

The standalone compiler can build multiple supported declarations using
one independent AnTT checker invocation. Use the checker package with
`--source` to get the driver and examples.

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified-batch.py" --compact-machine --kit direct-cli \
  checked "$l/affine.rt" "$l/offset.rt"
python3 -Es "$l/verified-batch.py" --check-compact \
  checked "$l/affine.rt" "$l/offset.rt"
python3 -Es "$l/test-compact-batch.py" direct-cli
```

Each input needs a distinct simple filename. It may contain one canonical
function or the pair of declarations described under helper calls.
The output directory appears only when all programs pass and their
candidate bytes still match. Replay takes the original sources separately,
requires exactly the requested set of outputs and runs no compiler or
generated program. Both modes check the final machine code against the
exact supported declarations. The default hosted batch additionally
checks Rattle's core logic and source theorems. Keep using that mode when
you need both checks.

### Verify the compiler's AnTT dispatch instructions

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verify-shims.py" rattle-linux-cli --test
```

The checker pins the order of all 144 AnTT slots and the five omitted
by reachability pruning. It reads all 139 remaining compiler stubs.
Legacy stubs contain two instructions. Guarded stubs have a five-word
prefix followed by the same two-instruction transfer. For each symbol it checks the load at
the exact byte offset from X27 and the branch through X16. The resulting
machine must equal the original machine with only X16 and PC set to the
loaded address. There is a theorem at the load's link address and
another for any placement where the same two instructions are fetched.
A third theorem per symbol follows ADRP, ADD and BLR at the matching
adapter. For any page-aligned placement it checks the destination and
return address, preservation of X27 and memory, and applies the dispatch
theorem conditional on the instruction fetches along that path.

For a guarded compiler the route theorem includes both branch outcomes.
A live X27 skips the refusal path and reaches the load with unchanged
registers apart from PC. With X27 zero, execution instead requests Linux
`exit_group(125)` at SVC and the next instruction is BRK.

The standalone startup check matches 20 instruction words at the entry
point. AnTT checks each block using the corresponding words as fetch
premises. The initial stack load and address calculation put the start
of the environment at SP + 8 × argc + 16. Each environment iteration
advances the pointer by eight bytes. A terminating zero leaves X27 zero.
An auxiliary vector iteration reads two words and advances by 16 bytes.
The tag and size comparisons distinguish AT_NULL, AT_PAGESZ and other
tags. The supported page sizes are 4096 and 16384. The error block
requests `exit_group(126)`. On the success path the final three words
copy SP into X4, form the syscall address in X28 and branch to the
runtime without changing X27. Tests also change the ADR destination to
X27 and ask the checker to reject the resulting clobber directly.

For the direct-entry compiler, `boot_4096` and `boot_16384` compose
the successful startup path at the ELF entry address. Starting with the
actual five instruction fetches for argument setup and environment
scanning, `startup_env` proves traversal of a finite list of nonzero
pointers followed by a null sentinel. `find_page` consumes any finite
sequence of auxiliary pairs whose tags are neither AT_NULL nor AT_PAGESZ,
followed by an AT_PAGESZ pair. Both inductions advance the live machine
through decoded instructions. Their list shapes specify how many entries
are present and require the corresponding values in memory.

Given those stack predicates and the fetched instruction words, the
proofs show execution reaches entry + 992 with X4 equal to the original
stack pointer modulo 2^64, X27 zero, X28 equal to entry + 80 and memory
unchanged. Two controls move the auxiliary pointer back one word and
the 16 KiB runtime target forward one instruction.

The [Pixel replay](startup-pixel.log) (`rt87-nullfull`) checked the
linked startup and all 139 stubs together on standalone compiler
`2c2b49850`. All four startup refusal controls and the prior mutation suite passed.

For any other value in the AT_PAGESZ pair, `boot_unsupported`
traverses the same environment and auxiliary lists and executes both
comparisons and the refusal block. At entry + 60 the next two words
are SVC and BRK, X8 is 94 and X0 is 126. The proof stops before the
system call. A negative control changes the status to 125, the value
used by the separate missing-host guard.

When AT_NULL precedes AT_PAGESZ, `boot_missing` proves the same exit
request from process entry. In `no_page`, the last auxiliary pair must
have tag zero, with no constraint on its value. Earlier pairs must have
neither tag zero nor tag six. Each skipped pair executes LDP, CBZ, CMP
and B.NE. The terminal pair takes CBZ directly to the two moves that
prepare the exit request. The induction reuses the four-instruction
step for both cases. The control tests the value field for zero instead
of the tag and must fail at `scan_missing`.

The four `image_*` theorems instantiate these paths with the 80
startup bytes copied directly from the ELF at its unrelocated entry.
The entry overlay now includes the following adapter through the RET at +884.
The model overlays those bytes on an arbitrary machine and sets its PC.
AnTT computes each little-endian fetch from the overlay. Only the
stack predicates and page-size conditions remain as inputs to these
theorems. A separate check requires the file-backed RX segment to
extend through both stack guard destinations, up to entry + 3544. Changing
the last byte of the runtime branch while keeping the instruction
specification fixed must invalidate `image_4096`.

The [Axon replay](startup-raw-axon.log) (`rt87-imagefull`) checked
all four image paths and 139 shims on compiler `2c2b49850`. The
altered branch byte and all earlier negative controls were rejected.

The runtime overlay spans 936 bytes starting at entry + 992. For both
supported page sizes, `argv_4096` and `argv_16384` compose the startup
result with six further fetches. At entry + 1016, X3 holds the initial
stack address, X7 and X9 point eight bytes beyond it, X2 holds the
64-bit word read there and X6 is zero. X27 is still zero and X28 still
points to entry + 80. Addresses wrap at 64 bits. Memory is unchanged.
This establishes the first argument slot read even when the word is
zero. It does not establish that the word points to a valid string.
The [extended replay](startup-argv-axon.log) (`rt95-argvfull`) checked
compiler `2c2b49850` on Axon and rejected an ELF overlay that loaded
X0 instead of X2 while keeping the instruction specification fixed.

The `scan_4096` and `scan_16384` theorems continue from that state
to entry + 1084. `argv_round` executes twelve instructions starting
at entry + 1016. These include the portable three-instruction carry
flip, a compare and unsigned conditional select, and the null test.
`argv_loop` uses induction on an arbitrary finite list of nonzero
argument pointers followed by a zero. Each nonzero slot takes one
more instruction to branch back. At the exit, X6 holds the largest
unsigned pointer (zero for no arguments), X7 points past the null
slot, X9 still identifies the first slot and X2 holds its original
value. Memory, X27 and X28 retain their values from the loop entry.
The exit skips the four words at entry + 1068 through + 1080.

`argv_to_env` separately proves that when the stack's argument count
equals the number of nonzero slots, the final X7 address coincides
with the initial environment address. The loop proof itself does
not require a correct count. Pointer arithmetic wraps at 64 bits.

The [Pixel replay](startup-scan-pixel.log) (`rt96-full`) checked the
scan on standalone compiler `2c2b49850` and all 139 shims. Changing
CSEL HI to LS in the runtime bytes failed at `scan_4096`. Replacing
the maximum with the minimum in the specification failed independently
at `argv_round`. The [Axon rebuild](startup-scan-axon.log)
(`rt96-rebuilt`) verified the optimized snapshot compiler's expected
digest `1ba418086`, edit controls, scan and 139 shims. The separate
count lemma was added after those jobs started. The [Moto replay](startup-count-moto.log)
(`rt96-distance2`) checked the combined declarations on `2c2b49850`.

The `string_4096` and `string_16384` theorems continue from the pointer
scan to entry + 1144. The MOV at +1084 saves the maximum pointer in X8.
Starting there in memory, `nul` requires a finite sequence of nonzero
bytes followed by a zero. The length is arbitrary and can be zero.
`string_round` checks the byte load, increment, carry adjustment, compare
and branch. `string_loop` takes the backward branch for every nonzero
byte. X6 ends one byte past the first NUL, modulo 2^64. The premise
concerns only the string at the highest address. It does not imply that
all arguments are valid or that a null pointer is mapped when argc is zero.

The two `environment_*` theorems additionally require the stack count
to match the argument vector. They apply `argv_to_env` and execute the
three moves at +1144 through +1152. At +1156, X1 points past the NUL,
X6 and X8 hold the original maximum, and X7 and X10 point to the same
environment used in the startup page search. X2, X9, X27, X28 and
memory retain the values established by the pointer scan.

[Workpool evidence](startup-string.log) records four checks. On Moto,
`rt101-final` checked the environment setup and 139 shims on compiler
`2c2b49850`. The optimized rebuild `rt101-rebuilt` reproduced
`1ba418086` and checked 139 shims and the string scan through +1144,
before the environment setup extension. On Axon, `rt101-faults`
rejected a byte load using X7 instead of X6 in the installed ELF and
an independent specification that advanced by two bytes. On Moto,
`rt101-envfault` rejected a MOV into X11 instead of X10 at +1148.

The `auxiliary_4096` and `auxiliary_16384` theorems follow the
environment pointer scan from +1156 to +1224. Its instructions match
the argument scan at +1016, with independent fetches at the second PC.
The proof reuses the same terminated environment as the initial page
search. X7 arrives at the same auxiliary vector. X6 holds the maximum
over both vectors, including when the environment is empty. X1 and X8
retain the end and start of the highest-addressed argument string, and
X10 retains the environment base.

The two `tail_*` theorems then execute a byte scan at +1224, copy X6
to X8 at +1280 and execute another byte scan at +1284. They require
two NUL-terminated byte sequences, one beginning at the combined
maximum and the other immediately after its first NUL. Neither
termination nor the meaning of the second string follows from the
pointer vectors alone. At +1340 X8 holds the second start and X6
points just past the second terminator. X1, X2, X7, X9, X10, X27,
X28 and memory retain their values from +1224. Each scan accepts
an empty sequence and uses 64-bit wrapping addresses.

[Workpool replays](startup-tail.log) checked these theorems and 139
shims against standalone compiler `2c2b49850` on Axon and the rebuilt
optimized compiler `1ba418086` on Moto. Axon's first combined check
timed out at 240 seconds. The full compiler check now allows 600
seconds and completed in 295 seconds. Smaller checks retain 240 seconds.
The optimized run used the prior timeout with the same proof text.
Separate controls rejected a changed branch at +1204 with the argument
loop intact, a reset of the running maximum, a minimum in place of a
maximum, and independently changed byte loads at +1224 and +1284.

The `bounds_4096` and `bounds_16384` theorems continue from the
same entry and stack predicates through 20 more instructions. They
compute X5 and X6 by adding 33,792 to the pointer past the second
terminator modulo 2^64 and rounding down to a multiple of 16,384.
The alignment is the same for both page sizes. The address calculation
reads a signed displacement at +1396 and branches over that word.
The checker independently requires a unique 48-byte `_input_bounds`
global aligned to eight bytes in writable, allocated NOBITS storage
inside the zero-filled part of the RW segment.

At +1424 X0 points to that symbol. The memory result equals the
original overlay with six consecutive little-endian 64-bit stores,
in order, of argv[0], the pointer past the argument string, the
start of the trailing string, argv, envp and the auxiliary vector.
Here argv[0] means the word at initial SP + 8, even for zero argc.
X27 remains zero and X28 points to entry + 80.

[Workpool replays](startup-bounds.log) checked this path and all 139
shims on Moto for standalone compiler `2c2b49850` and optimized rebuild
`1ba418086`. Axon rejected independent changes to the shift count at
+1360, the displacement at +1396 and the source of the store at +1400.
Each failed in `bounds_address`.

Both `bounds_*` theorems also trace the first Linux request from the
post-store machine. The checker requires a separate `_settings` object
of size 0x10000080 in writable BSS. Starting at +1424 the runtime reads
a signed displacement at +1440, puts the settings address in X7 and
calls X28 with request 99. The proof executes six instructions to
reach the adapter, thirteen to marshal its arguments, 29 unequal
compare/branch pairs and four instructions to select the syscall.
Immediately before the SVC at +852, X0 is the settings address,
X8 is 179, and X30 points to +1452. X27 remains zero, X28 still
points to +80 and the six stores are the only memory changes.
The theorem checks the actual SVC word without executing it.

[Workpool replays](startup-sysinfo.log) checked the composed startup
and all 139 shims against `2c2b49850` on Axon and the optimized
rebuild `1ba418086` on Moto. Pixel rejected changes to the displacement,
BLR register, syscall number and SVC word in `sysinfo_request`. The
ELF checks also rejected a shortened settings object and overlap with
the input bounds. All three earlier bounds mutations were rerun.

The continuation of each `bounds_*` theorem is conditional on a modeled
kernel reply. For any status in X0 and any resulting bytes in the first
112 bytes of `_settings`, `reply` advances the PC past SVC and keeps all
other registers and memory intact. The bytes are indexed by absolute
address. This includes an unchanged buffer on error and partially
written buffers. No successful syscall or valid memory report is assumed.

`resume_loads` follows the eight adapter instructions through RET and
then the three instructions at +1452. X13 is 8,388,608 and the two
little-endian words at offsets 32 and 64 are in X14 and X0, independent
of the returned status. `clamp_memory` executes the next 14 instructions.
At +1520 X14 equals the sum of the two words modulo 2^64, raised to
at least 8,388,608 and capped at 0x1551154542aa. The wrap happens
before either comparison. X27 remains zero, X28 still points to +80
and no memory outside the modeled kernel reply has changed since SVC.

[Native replays](startup-reply.log) checked this continuation and all
139 compiler shims on Axon (standalone `2c2b49850`) and Moto (optimized
rebuild `1ba418086`). Moto also rejected a redirected return, shifted
offsets for each field, and inversion of each conditional select.

Both page-size proofs continue to the second Linux call. From +1520,
`rlimit_request` follows the linked displacement, BLR and adapter for
request 97. At the SVC at +852, X8 is 163 (getrlimit), X0 is 3
(stack), X1 is the address of `_settings`, and X30 points to +1552.
The instructions leave memory unchanged. The second modeled reply
advances PC by four, assigns an arbitrary status to X0 and permits
arbitrary output in the first 16 bytes of `_settings`. The rest of
the first response is preserved.

`resume_limit` follows the return to +1552 and loads the first
little-endian word of that output. `stack_choice` uses 8 MiB when
the 64-bit status has its sign bit set, and the loaded word otherwise.
At +1608 X12 is the smaller of this soft limit and the prior memory
target. X6 is X12 rounded down to a multiple of 16,384. The second
conditional select reuses the comparison flags. X14 holds 8 MiB
when the soft limit exceeds the target and the soft limit otherwise.
X27 remains zero and X28 still points to +80. The proof permits
zero and unbounded limits and does not assume a successful call.

[Workpool replays](startup-rlimit.log) checked both startup paths and
139 shims on Moto for the standalone and optimized compiler images.
Axon rejected a changed syscall number and displacement, a shifted
soft-limit field, inversion of each of the three conditional selects,
and a different rounding shift. Each failed in the expected theorem.

The entry proof carries the original stack pointer in X4 through the
argument, environment and auxiliary vector scans. X5 holds the computed
aligned stack top after the bounds calculation. The syscall adapter saves
these values in X21 and X22 and restores them around both modeled replies.

Starting at +1608, `stack_guard` follows 19 instructions. Let
`base = (X5 - X6) mod 2^64` and `need = (base + 20512) mod 2^64`.
X6 becomes base, X3 becomes base plus 16384 modulo 2^64 and X1
becomes need. If need is unsigned less than or equal to the original
stack pointer, control transfers to +1704. Otherwise `reject_stack`
proves the branch at +1684 goes to +3544. Memory and X27/X28 survive
the comparison. `follow_guard` composes these results with the selected
stack size for each supported page size.

When the comparison succeeds, `signal_request` follows 66 more
instructions from +1704 to the SVC at +852. It proves Linux ARM64
syscall number 135 (rt_sigprocmask), arguments (3, base, 0, 8) in
X0–X3, and return address +1724 in X30. This is a probe. The request
theorem stops before SVC.

[Workpool replays](startup-guard.log) checked both page sizes and
139 shims on each compiler image. The first run (`rt107`) covered
the stack comparison and rejected six changes to saves, restores,
arithmetic and branches. The second (`rt108`) included the probe
and rejected three changes to the request number and arguments.
Both optimized rebuilds matched the pinned compiler digest.

For any returned status, `probe_reply` advances past SVC and updates
X0, assuming no change to memory or other registers. `resume_probe`
executes the eight adapter return instructions and three instructions
at +1724. If the low 64 bits of the reply encode −22, `accept_stack`
follows the branch at +1736 to +1796. Otherwise `retry_stack` follows
six instructions from +1756 and five more from +1588. X12 becomes
`min(floor(previous X12 / 2), 8388608)`. X6 holds that value rounded
down to a 16 KiB boundary. The proof uses the unrounded candidate for
the next halving.

`finish_probe` reestablishes the input predicate of `follow_guard` at
+1608 with this new candidate, the same stack bounds, host registers,
X14 and memory. This allows the same proof to apply again. The separate
arithmetic theorem `retry_exhausted` assumes that a zero-size candidate
fails the unsigned guard at these bounds. The first retry caps X12 at
8 MiB. Ten further halvings leave at most 8192 bytes, aligned to zero.
Under that assumption the guard therefore rejects the eleventh retry
if reached. This does not establish termination for arbitrary machine
states or guarantee that a syscall returns.

The [Workpool replay](startup-retry.log) checked both page sizes and
139 shims on the standalone image on Axon and the rebuilt optimized
image on Moto. Six changed instructions were rejected, covering the
status constant, predicate, retry shift, conditional select and both
branch destinations. Two arithmetic controls removed the halving or
included a full alignment unit in the zero-size claim. AnTT rejected
both in the expected declarations.

On the accepted path, `record_settings` executes 14 instructions
from +1796. X13 receives the low stack address from X3. X12 becomes
the smaller of the unrounded candidate and X14. The proof checks
three eight-byte stores against the ELF symbol `_settings`. Its
first word points 128 bytes beyond the symbol, the second holds
268435456 and the third holds the new X12. The memory equation
retains all other bytes, including the remainder of the earlier
syscall scratch area.

`load_markers` follows fifteen instructions from +1856, skipping
three embedded displacements. It proves X3 is zero at this image
base and that X6 and X7 equal the start and exclusive end of the
RELA range obtained independently from the ELF dynamic table.
The branch at +1924 reaches +1948 for a nonempty table or +1928
for an empty one. `launch_settings` connects this state to the
accepted probe while preserving X12, X13, X27 and X28.

The [Workpool replay](startup-settings.log) checked 139 shims and
both supported page sizes on Moto for the standalone compiler and
Pixel for the optimized rebuild. Both images have nonempty tables.
Moto rejected five changes to the stack selection and settings
writes, three changes to the linked markers and an inverted branch.
These runs do not exercise the empty-table path.

The model assumes readable, mapped stack and instruction memory. It
does not establish loader placement, valid stack layout, termination
on unterminated vectors, kernel behavior, the units or accuracy of the
returned fields, absence of arithmetic wraparound, the relocation
loop body, or execution at +3544.

The ARM64 `_overflow` reporter replaces the inherited x86 bytes in the
ordinary Linux runtime. `verify-overflow.py` checks its 27 AnTT declarations
directly from the linked ELF bytes: `OVERFLOW_ENTRY` pinned to the actual
`_overflow` symbol address, all five unsigned range checks (`x4`, `x0`,
`x1`, `x2`, `x10`) with register/memory preservation, five derived
`skip_x*` step theorems, their end-to-end composition
(`overflow_entry_traps`) from `OVERFLOW_ENTRY` and 22 concrete ELF fetch
words into the `brk #1; udf #0` trap block, both `main` and `<unknown>`
diagnostic branches on `x14`, the `SYS_write` request (`x0 = 2`, `x8 = 64`,
`svc #0`), the unconditional branch back to the trap, and both embedded
message strings. Run it with `--test` to check all ten
negative controls, and run `test-overflow.py` on Linux ARM64 to exercise a
real stack overflow in both `--mixed` and `--strict` builds.

### Zero-search difference-bound witness checker and slot patcher

`dbm_witness.rt` implements a pure-Rattle, zero-search, zero-recursion,
zero-allocation difference-bound witness checker (`a - b <= c` over Z,
including reflexive empty witnesses and negative-cycle rejection).
`test-dbm-witness.py` validates 140 differential, boundary, overflow,
and adversarial cases against a Python oracle. `verify-dbm-witness.py`
checks 18 AnTT declarations proving soundness and completeness of
`checked_add_i64`'s sign-bit overflow guard, the biased-`Nat` exact
signed addition law (`checked_add_bias_exact`), signed DBM telescoping
with negative edge weights (`signed_diff_telescope`), reflexivity,
negative-cycle contradiction, and the AArch64 machine-code bridge
(`adds_cset_vs_exact`: `adds x2, x0, x1; cset x0, vs` matches `overflows`),
with `--test` rejecting four mutated modules. The verifier pins all bytes of
the reviewed source. Update that pin only after reviewing source changes.

For the 211-crate strict CLI lowering, run from this directory with the
matching native Linux checker, model tree and installed kit. Set `KIT` and
`CHECKER` to their paths. The last line of the test output is the receipt.

```bash
set -eo pipefail
"$KIT/compile-native.sh" --strict dbm_witness.rt dbm
python3 verify-dbm-witness.py --checker "$CHECKER" --elf dbm --test | tee checks.log
tail -1 checks.log > dbm.json
python3 verify-dbm-witness.py --checker "$CHECKER" --elf dbm --replay dbm.json
```

This checks the entire 23-word symbol against a restricted template and
adds eleven AnTT declarations to the eighteen DBM declarations. One checks
the ADD and three check the TST/MOV/CSET sign sequences. Two fetch and
execute the mask and CMP pairs for Boolean inputs and prove the resulting
Z flag. The model decodes the unshifted 32-bit CMP with UXTB and excludes
WSP as the first operand. Two more fetch the conditional branches and
check taken and fallthrough PCs, including the backward edge. Two execute
the return blocks, checking the tag, payload, virtual stack pop through
X4, return PC, SP and memory. The last proves the option tag from the
lifted predicates. Seven ELF controls change the ADD operand, both
comparison operands, both branch polarities and both return values.
Replay reruns the checker and controls before comparing the canonical
receipt. It binds source, ELF, generated module, checker, verification scripts
(including the mutation policy) and the manifests
and AnTT sources of all six mounted projects, including unused modules.
The verifier checks those inputs before and after
the run. Use a stable trusted tree. Changes to the projects require a new
receipt, including when upgrading from the older receipt format. Retain
the original receipt separately.

For DBM, overflow and shim proof mutations, the first primary diagnostic
in the generated module must name the expected declaration and report a
recognized proof failure. Notes, quoted names and later errors cannot
substitute for that diagnostic. The checker must also exit with status 1
and report matching module and project rejection counts. The cycle mutation
allows a zero-weight self-loop while preserving the proof’s arguments.
Limits, signals and incomplete reports fail the run.
Run `python3 test-dbm-receipt.py --checker "$CHECKER"` here to exercise
the report parser and project binding with injected faults, check Z for
arbitrary register values and exclude WSP and shifted UXTB encodings.
These checks do not establish which axioms or native operations a theorem
uses. The receipt above covers fragments that start in separate machine
states. The illustrative ADDS/CSET theorem is separate from the emitted ADD.

### Composed checked addition

Run the separate path checker on the same ELF and model. It does not
consume a receipt as evidence. It checks the full `dbm_witness.rt` digest
against the reviewed source pin before invoking AnTT. The emitted module
records both the source and ELF digests as comments for identification.
The source control changes `Some(s)` to `Some(a)` and must fail the pin.

```sh
python3 verify-dbm-paths.py dbm --checker "$CHECKER" --test --emit CheckedImage.antt --emit-callers Callers.antt
```

The generated `checked_image` theorem puts the 23 words extracted from
`dbm_witness::checked_add_i64` at the symbol's address in the model and
starts with arbitrary registers and surrounding memory. It discharges
the word-load premises of `checked_add`. The checker follows actual PC
fetches through the first ten instructions and, for matching input
signs, a second six-instruction block. The four Boolean combinations
select three paths. Mixed signs return in 13 steps. Matching signs with
a safe sum take 19 steps, including a backward branch. Overflow takes
20 steps. Each path establishes the option tag in X0, the payload in X2
(zero on overflow), the return PC loaded through X4, X4 advanced by eight,
unchanged architectural SP and unchanged memory. The proof also preserves
the vector register file and X3, X5, X12–X15 and X28, matching the frame
in `IntegerFlags.Translation.outcome`. The guarded step fetches at the
live PC, decodes, requires `is_predictable` and applies the same
`permitted` predicate as the straight-line checker. The only allowed
data access is the virtual-stack return pop (word `0xF840849E`).

Each path also proves a signed arithmetic postcondition. With `bias`
mapping a signed value to its value plus 2^63, success establishes
`bias(X2) + 2^63 = bias(input X7) + bias(input X6)`. On overflow, no
64-bit word can satisfy that equation in place of X2. This rules out
both a wrong payload and a spurious refusal of a representable sum.
The controls change the equation by one and separately alter each
branch displacement, the success tag and the overflow payload. Two more
controls replace a redundant X0 clear with either an X3 clear or a load
from X4 into X0. The next instruction overwrites X0, so testing only the
returned arithmetic value would miss both changes.

### Repeated additions and both witness callers

The [Moto replay](dbm-paths-moto.log) (Workpool `rt81-complete`) checked
46 declarations in the arithmetic and path module and nine in the
caller module, then rejected all 18 controls. These counts include
definitions and shared laws. The log identifies the exact ELF.

The same invocation checks `prefix_bound` by induction on the number of
successful additions. `origin` starts at a potential with zero weight.
`seed_edge` starts with the first edge's weight, as in negative-cycle
replay. Each extension supplies an arbitrary machine with the previous
sum in X7, the next edge's weight in X6, and a potential satisfying the
edge inequality. Its X0 tag must be one **after execution** of the linked
addition. The next total is read from that execution's X2. The proof uses
`checked_image` to establish exact signed addition at each extension.
`witness_bound` derives the requested inequality given the final biased
comparison. `no_negative_cycle` rules out a negative total when the
initial and final potentials coincide. Reversing an edge inequality or
accepting an error tag must invalidate the induction.

The checker also generates a separate `Callers` module from the same
ELF. In each caller the ADR and pre-indexed STR fragment proves that
X4 decreases by eight and that an eight-byte load from the new slot
recovers the continuation address. This requires X4 to be at least eight.
A separate theorem executes the extracted BL at the reviewed word offset,
proving that the target equals the checked helper's symbol address, that
X30 contains the expected link address and that X7, X6 and X4 are unchanged.
Two more theorems per caller start at the continuation with X0 set to
zero or one. They check the stack adjustment, X2 and X12 preservation
and the exact failure or fall-through PC. Per caller, rejection controls
change the ADR displacement, the register stored on the stack, the call
displacement and the error-branch displacement. The indices and
frame sizes in `dbm_callers.py` are specific to this build.

The [composed replay](dbm-handoff-moto.log) on Moto (Workpool
`rt81-bridgefull`) checked 57 declarations in the extended module and
nine in the caller module. All 21 refusal controls passed.

The additional proofs generated by `dbm_handoff.py` compose each
call in one machine image. At entry the six caller words and the 23
helper words are installed at their linked addresses. The caller's X4
must put the entire eight-byte return slot above both code regions.
`isolate` proves a four-byte instruction fetch below that slot survives
the store, and `reload8` proves the slot reads back the saved address.

For each caller, `launch` executes ADR, STR and BL in sequence and
preserves both input operands. `handoff` supplies all 23 fetch proofs
from the resulting memory to `checked_add`. It proves a successful
machine return on both arithmetic outcomes, the exact continuation PC,
restored X4 modulo 2^64 and unchanged memory except for the slot.
`through` then executes the three continuation instructions directly
from that memory, proving the frame adjustment, preservation of X2 and
X12 across those instructions, and the destination selected by overflow.
The three new refusal controls allow one byte of code overlap, shift the
expected return by four bytes, or swap the continuation destinations.

These local theorems leave the caller's edge lookup, bounds checks,
placement of its stack and construction of a valid prefix from arrays
open. The induction still uses the helper image independently.

The machine-level result uses the ARM64 model.
It assumes readable memory, including the virtual stack. It does not
prove instruction permissions, every ABI preservation obligation, the
source parser, the DBM loops, the rest of the ELF or compiler correctness.
The mapping from the source's signed overflow test to the sign predicates
is still a specification choice.

`python3 test-native-workflow.py "$KIT"` runs in a source checkout with
a newly staged compiler. It compares strict builds of three programs from
different checkout roots, runs the DBM and workflow oracles, and exercises
journal recovery and competing writers. The CLI maps flock to Linux
AArch64 syscall 32. Older kits reject the journal at link time. For
reproducible strict builds invoke the wrapper from the source directory
with a simple filename such as `journal.rt`. Absolute input paths can
appear in panic locations and change the ELF build ID.

`slot_image.py` implements a transactional ARM64 dispatch-slot patcher
matching the `ldr x16, [x27, #8*slot]; br x16` pattern checked by
`verify-shims.py`, plus `B`/`BL` +/-128 MiB relocation encoding/decoding,
16-byte absolute veneers (`ldr x16, #8; br x16; .quad target`), and
`fsync` + parent-directory `fsync` atomic writes. Same-or-smaller updates
patch in place without dirtying trailing bytes; growing updates allocate
in the tail reserve and flip a single 8-byte entry pointer, rolling back
atomically on stale images, duplicate edits, or exhausted reserve
(`test-slot-image.py`).
With the `--source` checker package and a standalone kit, also run

```sh
python3 -Es "$l/test-standalone.py" direct-cli
```

This exercises real proof requests with empty and populated environments.
A private test image also starts with a nonzero X27 and redirects the
hosted branch to exit 124. The new scan must still refuse with 125.
Reverting just the scan to X17 must reach the alternate exit.
The proofs assume the supplied fetches, valid Linux startup memory and
preservation of reserved X27 between startup and each call. The hosted
case also assumes readable table memory and valid function pointers.
The results stop at the indirect transfer or syscall request. They do
not verify Linux, the full startup path, the host loader, Rust functions,
the rest of each argument adapter or the proof kernel itself. A different shim list requires reviewing
the pinned interface and reachable set.

### Check an optimized helper call

The separate two-function path validates a direct BL from a caller into
a non-inlined arithmetic helper. The full bundle retains the original PC-relative
distance and both return sequences from the linked ARM64 code. Run
these commands with a source-enabled checker and a matching strict kit.

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified_call.py" build --prove-source "$l/nested.rt" nested
python3 -Es "$l/verified_call.py" check "$l/nested.rt" nested
python3 -Es "$l/verified.py" build --exact-source "$l/affine.rt" flat
python3 -Es "$l/equivalent.py" --left-call "$l/nested.rt" nested "$l/affine.rt" flat
python3 -Es "$l/test-call.py" rattle-linux-cli
```

Use the exact spelling in `nested.rt` or `scaled.rt`. The caller starts
with `helper(a, b)` and applies wrapping addition, subtraction or
multiplication with `a`, `b` or a decimal u64. The helper and caller
together may have up to 16 wrapping operations. The two contracts must
be supported arithmetic equations. For a chain, AnTT renders the source
and evaluates each intermediate result from the same sequence of operations.
Inlining, an unsupported frame shape, a backward call or an out-of-range
helper can prevent validation. In full bundles the Python packager uses
both ordinary linked symbols and puts traps in the alignment gap.

With a compiler that supports `--word-call`, use the compact path to have
Rattle itself link the entire image. It requires a local caller with one
direct call to the named leaf and one final overflow jump. The leaf must
return and have no relocations. The linker packs both functions together,
rebases BL and traps the overflow edge. Each function is at most 256 bytes.
The candidate remains non-executable until checked.

```sh
k=call-cli
python3 -Es "$l/verified_call.py" build --compact --check-pie --kit "$k" \
  "$l/scaled.rt" scaled
python3 -Es "$l/verified_call.py" check --compact "$l/scaled.rt" scaled
python3 -Es "$l/verified-batch.py" --compact-machine --kit "$k" \
  mixed "$l/nested.rt" "$l/affine.rt" "$l/scaled.rt"
python3 -Es "$l/equivalent.py" --left-call --left-compact --right-compact \
  "$l/nested.rt" mixed/nested "$l/affine.rt" mixed/affine
python3 -Es "$l/test-native-call.py" "$k"
```

The optional `--check-pie` builds an ordinary optimized executable too,
checks its call destination and compares both functions, allowing only
the two relocation changes above. Replay proves the compact ELF from
the two delivered files and the original source. It does not attest
that an ordinary build was previously compared.

AnTT checks both declarations against the supplied bytes, both contracts,
uniqueness of the caller's result, the full ELF and the decoded write.
It checks each fetch at the actual PC. The 24 writable bytes are reused
as a nested continuation, one spill and a return slot after input. The
proof checks the final contents of all three slots, the guard register,
the virtual stack and the same I/O error cases as the single function.
No assumption that the branch reaches the callee substitutes for execution.
The extra branch to the ordinary runtime on stack exhaustion is unreachable
in this fixed frame. Linux loading and syscall behavior remain assumptions.

### Prove agreement between two optimized programs

Use the checker packaged with `--source` and a matching optimized CLI.
Give each input a distinct filename. The functions can have the same name.
For example, let `before.rt` return `a.wrapping_sub(b).wrapping_add(b)` and
`after.rt` return `a`. Give both the contract `ensures value { result ≡ a }`
in the exact format described below.

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified-batch.py" results before.rt after.rt
python3 -Es "$l/equivalent.py" before.rt results/before after.rt results/after
```

The batch checks core logic, interfaces and contracts once in a private
directory. Each file gets its own Rattle source theorem and exact machine
checks. Only a successful batch publishes its output directory. There is
no reusable cache of core proofs between invocations.

Run `python3 -Es "$l/test-batch.py" --kit rattle-linux-cli --run` to
exercise 15 programs including wrapping, selection, and bitwise cases.
With a previously prepared pair of `sources/` and `programs/` directories
use `--replay PARENT` in place of `--kit rattle-linux-cli`. Replay checks
the exact inputs, machine theorems and two agreement proofs. Omit
`--run` to check without executing any of the example programs.

The comparison regenerates both bundles from the supplied sources and
linked bytes. AnTT checks both executions from independent machine states
with the same 16 input bytes. It applies the first result's uniqueness
proof to the second result's contract proof. This requires compatible
predicates and can reject mathematically equivalent specifications
with different spellings. The conclusion covers the eight bytes requested
at the write boundary after a full read. It assumes Linux syscall semantics
and does not compare elapsed time or force the kernel to accept a write.

### Build one checked function

Unpack the optimized Linux CLI and the machine checker together. From
their parent directory, run the following on Linux ARM64.

```sh
l=leaf-check/port-macos/linux-arm64
python3 -Es "$l/verified.py" build "$l/affine.rt" result
python3 -Es "$l/verified.py" check "$l/affine.rt" result
python3 -c 'import struct,sys; sys.stdout.buffer.write(struct.pack("<QQ",11,5))' \
  | result/program | od -An -tu8
```

The result is 60. To supply your own function, use one public
`#[inline(never)]` function with two `u64` arguments named `a` and `b`
and a `u64` result. Use the modular arithmetic or min/max contracts
shown in the examples. The expression can chain up to 16 wrapping
additions, subtractions or multiplications by either argument or a
decimal `u64` constant. Write constants without a suffix, leading zeros,
sign or separators. Alternatively, use one unsigned comparison and
select between arguments, or use one bitwise operation on the two words.
For the latter, follow [xor.rt](xor.rt). The expressions `a & b`, `a | b`
and `a ^ b` have predicates `result ≡ bit_and a b`, `result ≡ bit_or a b`
and `result ≡ bit_xor a b`, respectively. The checker rejects unsupported source,
lowering or proof obligations.

For example, [offset.rt](offset.rt) subtracts 48 after adding its two
inputs. Its executable returns 0 for 47 and 1, and wraps to 2^64 − 48
for 0 and 0. The postcondition can describe a single modular operation,
a product or sum followed by addition, or a sum followed by subtraction
using an explicit addition of 2^64. The checker requires a proof that
the postcondition uniquely determines the result.

The build creates a private driver so the compiler retains the function
with dynamic inputs. It uses `--strict` for the application. The compiler
reports that its intermediate link has no proof. The independent check
then checks four leaf declarations, the executable behavior and the
host frame before publishing the directory. Compact builds check three
leaf declarations.
The two original declarations remain in `Leaf.antt`. The checker driver
regenerates the files and adds the byte and host frame proofs in memory
on each check, so existing bundles keep their format. Only `program` is executable.
`linked.elf` records the compiler output for checking the symbol against
the original instructions. The driver is outside the theorem and absent
from `program`. Keep the full directory for replay. Pass the original
source to `check`, which uses neither the compiler nor the generated
executables. This validates the small expression model and its uniquely
determining contract. This check trusts the checker and covers only
the supported grammar.

With a checker packaged with `--source`, add `--prove-source` to
`verified.py build` to also run Rattle's source prover. It rebuilds
the core logic, interface and contracts, then checks the same declaration
with an empty main before compiling the executable. It requires the
matching host and compiler image throughout the build. This extra check
can take tens of minutes on a phone. The replay command checks the
executable proofs independently and does not rerun the source prover.

For a certificate that includes the UTF-8 source bytes, use the exact
layout of `offset.rt` or `affine.rt`, including the license line and final
LF. Both commands must request the same mode.

```sh
python3 -Es "$l/verified.py" build --exact-source --prove-source "$l/offset.rt" checked
python3 -Es "$l/verified.py" check --exact-source "$l/offset.rt" checked
```

In this mode AnTT renders the function header, expression, decimal
operands, clauses and punctuation from the name and syntax trees. The
executable theorem requires equality to every byte of the input file
and checks the rendered contract's meaning for every candidate output.
The same modeled expression supplies the syntax and the value written
to stdout. Noncanonical whitespace or comments fail the equality.
The proof still relies on the selected grammar, the interpretation of
its operations as Rattle operations and faithful file input to the checker.

Use `python3 -Es "$l/test-verified.py" rattle-linux-cli` for runtime and
mutation checks.

### Full-width output

Pass `--stdout` to `compile-leaves.sh` for a complete ELF that accepts
the same 16-byte input and issues one write of eight little-endian result
bytes to stdout. Its exit statuses are 0 for a complete write, 125 for
an incomplete read, and 126 for an incomplete write. The program does
not retry partial transfers. A partial write may have produced a prefix
of the result. The model assumes Linux returns from both calls. A signal
that terminates the process is outside this assumption.

The generated theorem checks the exact ELF file, follows the read,
checks the full result and the store to the buffer, checks all write
arguments and follows all three paths to exit. The read and write
continuations use the syscall PC plus four. The model allows two input
word locations for loads and only the first word for a store. Use
`exit-image.py --stdout --replay` to replay the proof or
`test-exit-image.py stdout --stdout --checker ./antt-linux` for the
differential and mutation tests on a directory of three example bundles.

Use `--call` in place of `--stdout` to keep the entire optimized function
including its virtual stack pop and RET. The adapter loads both arguments,
uses the first input slot as an eight-byte return frame and falls through
to the exact linked function bytes. RET must skip a BRK instruction to
reach the writer. AnTT follows the actual PC, checks the frame and the
final X4 adjustment, and checks the result written over that frame. The
separate leaf proof also checks the function at its original address.
Use `--call --replay` for replay and `test-exit-image.py stdout --call
--checker ./antt-linux` for the additional frame and return controls.

Use `--unique` instead of `--call` to require a further theorem for the
same executable. For every pair of input words and every candidate
result, if that candidate satisfies the source postconditions it must
equal the value written by the program. The checker also proves that
the actual value satisfies those clauses. This rules out two different
implementations satisfying the same underspecified contract. It still
relies on the mapping of Rattle expressions and clauses to AnTT. The
`--unique` mutation test repeats one half of the maximum contract in
place of the other. The original maximum still satisfies the remaining
clause, but the uniqueness obligation must fail.

For a bundle containing the three examples in `--unique` mode, run
`python3 "$l/replay.py" ./antt-linux /path/to/bundle`. This compares the
sources to the local examples, reads the linked programs, regenerates all
six proof modules, compares the saved proofs and executable bytes and
checks 32 declarations together in one AnTT process without a cache.
An older saved leaf module must match the original two-declaration
generator byte for byte. Replay checks the strengthened three-declaration
form for every leaf regardless of the saved format.
Add `--exact-source` to replay to strengthen each regenerated process
theorem. After checking the original archive, the replay proves equality
to the bytes of each declaration from `#[inline(never)]` through the
closing brace and LF. File comments, blank lines between declarations
and the example's unconfined main are outside these byte equalities.
The checker requires the same executable bytes in both modes. Replay
never runs a supplied program or reruns Rattle's source prover. Use
`test-replay.py` without the flag to exercise the negative controls.

When using the hosted CLI installed with `--optimize`, pass `--strict`
before `--call` or `--unique` to compile the application with `-O3 --no-fallback`
and the precompiled library. See [CLI.md](CLI.md). Whole-program
optimization remains the default for the leaf checker.

This path replaces the original main and runtime. It gives no guarantee
for their behavior. Use the same source and linked program to replay.

## Verification boundary

The bootstrap compiler links every program with `--unproved`. The platform
layer changes encodings and startup behavior. The upstream x86 and macOS
theorems do not automatically apply to it. A fixed point detects drift
between generations and can also reproduce the same compiler bug.

[The AnTT tests](../../rattle/compiler/backend/arm64/model/tests/flags/README.md)
cover linked arithmetic and carry handling. [Direct branches](../../rattle/compiler/backend/arm64/model/tests/relative/README.md)
and [sparse constants](../../rattle/compiler/backend/arm64/model/tests/constants/README.md)
have separate model checks. Run `antt check --no-cache src` in each
project with the repository's pinned checker. The projects use the
native natural-number extension.

To check the source function on the Mac with its prepared logic tree,
run the following from the repository root.

```sh
python3 port-macos/linux-arm64/prove-witness.py "$RATTLE" port-macos/build/arm64/rattle
```

This checks all eight leaf functions in `witness.rt`, `wordmath.rt` and
`chains.rt` against core contracts with the macOS seed prover, substituting an
empty main for the I/O driver. It requires the prover to reject a changed
expression under each original contract. To compare the additional three
functions with the proof inputs, run

```sh
rattle-linux/compile-native.sh --release "$l/wordmath.rt" wordmath
python3 "$l/witness.py" --wordmath wordmath
```

The source and machine checks establish the same arithmetic result
independently. Matching symbols and calling convention remain trusted.

`native_elf.py` checks LOAD bounds and permissions, entry alignment, the
relative relocation type and recognized instruction patterns. Its pattern
counts are diagnostics. A literal can look like code, and an opcode
change can hide a site. `test-native-elf.py` includes nine corruption
controls. When the i64 accumulator from the optimized standard library
is present, two additional mutations change its signed-overflow branch
and its store. [CheckedSum.antt](../../rattle/compiler/backend/arm64/model/tests/flags/src/CheckedSum.antt)
checks the ADDS result and the B.VS target for arbitrary operands and
PC. That branch uses V alone. It needs no inversion of C. The linked
witness additionally matches every word of two
specific function symbols to proof inputs. The O3 checks match the remaining
addition after inlining and three functions from `wordmath.rt`. There is no general proof of
source elaboration, pass selection, code layout, the syscall adapter,
concurrent execution, ELF loading or the entire compiler executable.
