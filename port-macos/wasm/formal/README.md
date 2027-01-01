# Checking emitted Wasm

Two different paths emit Wasm. The small direct pilot has a theorem for
every export of one exact module. The CLI has a theorem for its active
data segment. Neither result proves the whole CLI.

The [generated library workflow](../direct/README.md) extends the AnTT
instruction model to bitwise operations and signed LEB128 constants.
It checks source spelling, full image serialization and per-export
semantics for each submitted canonical library. The Lean theorem below
still concerns the original fixed image. Run `node direct/measure.mjs`
from port-macos/wasm for a separate 128-function arithmetic workload.
It builds the expected results from the generator before parsing, checks
every run, and reports median and nearest-rank p95 milliseconds over
21 samples after five warmups. Build time includes validation and V8
module creation. Run time includes bigint calls and storing results,
with verification outside the timed interval. It measures warm process
behavior on a shared host and excludes proof time.

## Reproduce the direct pilot

Run from `port-macos/wasm` with Python 3.10+, Node, Lean 4.37.1 and a
native AnTT checker compatible with the repository's IntegerFlags project.
The checker must be able to create a temporary sibling of that project.

```sh
d=$(mktemp -d)
python3 formal/emit.py ../linux-arm64 "$d/leaves.wasm"
node formal/test-oracle.mjs "$d/leaves.wasm"
python3 formal/check.py "$d/leaves.wasm" --lean lean --antt "$ANTT"
python3 formal/controls.py "$d/leaves.wasm" --runtime --lean lean --antt "$ANTT"
```

Each flag can run separately on another machine. Use the same image and
compare the printed SHA-256 from both checkers. The reviewed 207 bytes have
SHA-256 `00411fdd1d7132ed1837e001dbb7519d4dd88d0cae7fb14cdcd1f5c38b38ec1f`.
For a separate Linux kit, pass `--source /path/to/leaf-check/port-macos/linux-arm64`
to the AnTT commands and use that kit's `antt-linux`. The kit needs the
matching native extractor, sources, model project and libraries. Use
`ulimit -s 65536` on Linux. The checker runs without its proof cache.

* [Wasm.lean](Wasm.lean) contains the complete reference image. The driver
  replaces the literal with the supplied bytes for each check. The kernel
  reduces the decoder on those bytes, including the type, function and
  export tables, zero locals, body lengths and end instructions. There
  are no imports, other sections or trailing bytes. Only the fixed ASCII
  names, indices, two i64 parameters, one i64 result and one-byte lengths
  of this profile are supported.
* `lower_correct` proves by induction that lowering an expression pushes
  exactly its wrapped 64-bit value while preserving an arbitrary stack
  and continuation. The driver also requires Lean to prove that rendering
  its expression trees and pairing them with export names reproduces the
  native extractor's output. Both checker modes regenerate the bundle
  from the source directory. `executes` connects the decoded function to that
  lemma. `contracts` proves all ten postconditions for every pair of
  64-bit inputs, including ties and wraparound. A stuck computation or
  leftover operand cannot satisfy the result. The comparison flag models
  the two i32 values produced by i64.lt_u. Select accepts only such flags.
* [Wasm.antt](Wasm.antt) consumes each body byte through the final end.
  [check.py](check.py) verifies the envelope independently, regenerates
  the pinned script from the three source files and constructs eight
  equalities to the native backend's IntegerFlags.Translation.value.
  The equalities hold for arbitrary naturals. The Wasm interpretation
  applies to the input range from zero through 2^64 minus one.
* [bundle.py](../bundle.py) embeds the reference bytes. The standalone
  [pilot.js](../pilot.js) compares the newly emitted array with them
  before instantiation. This is an identity check, not a proof replay.
  Run both checkers after any change to the emitter, model or fixtures.

[controls.py](controls.py) validates and executes six changed modules.
Replacing addition, reversing subtraction, reversing select operands,
switching to signed comparison and redirecting an export change behavior.
Adding a custom section preserves the sampled behavior but violates exact
identity. All six must fail the runtime identity guard before execution.
Lean must reject each at the decoding equality. AnTT must report a type
mismatch for each changed body. The Python envelope check rejects the
redirected export and the custom section. A separate control reverses
the extracted subtraction while holding the module fixed. Lean must
reject the expression equality. Timeouts and unrelated failures fail the suite.
The Lean driver checks the printed dependencies of the final theorems
against propext, Classical.choice and Quot.sound and treats warnings as errors.

[test-oracle.mjs](test-oracle.mjs) independently changes 56 export
indices, flips 23 local operands, substitutes 18 arithmetic operators
and changes two unsigned comparisons to signed ones. It requires all 99
modules to instantiate and disagree with the contract formulas. Two
calls per export suffice for these mutations, using 3 and 2^63 + 7 in
both orders. A second set from Duet uses (0, 1) and (2^64 − 1, 2).

Lean proves the first set distinguishes the eight named functions and
that one call per export cannot detect all index changes. For any one
input pair, either minimum or larger returns the same value as undo.
Coverage for the other mutation families is an executable test.

## CLI packaging

[Package.lean](Package.lean) proves round trips for bounded unsigned LEB
lengths and the signed offset 0x400000. For any file fitting in the
128 MiB initial memory, `loaded` proves the modeled active segment places
every byte at base plus its index and preserves all other addresses.
The companion theorem `checked` gives the same guarantee for any output
whose runtime prefix and decoded data match. The file here is the
mapped prefix selected by the ELF loader.

Before compiler instantiation and packaging, `checkedRuntime` asks V8
to validate the module and checks that it defines one exported, unshared
wasm32 memory with 2048 initial pages and no maximum. The canonical
memory declaration, the fault and syscall signatures from vm.rs,
and absence of a start function,
data section or data count are required. The runtime code and ABI are
still trusted. This profile accepts fewer than 128 numeric function types,
with one-byte arities and import indices. The theorem stops before the first guest instruction.

[host.mjs](../host.mjs) checks each actual package against the runtime
and mapped file, parsing the lengths and offset independently of the
encoder. After building the VM run `node formal/test-package.mjs` to
compare instantiated V8 memory at six sizes and exercise 48 controls.
Seven further fixtures are valid Wasm but have incompatible runtime
profiles, including exchanged import signatures.
The Lean check above also checks the packaging and trace theorems.

## Stage replay and package consumption

[Replay.lean](Replay.lean) models successful consumer checks. `minimal`
proves that accepted length encodings equal the emitted representation. `complete` proves
that every in-bounds emitted package satisfies the readback conditions.
`canonical` and `unique` show that the exact runtime and one mapped file
determine the package and that two different files cannot decode from it.
`loadedImage` relates a replayed ELF prefix to every byte in the initial
guest memory, including zeroes beyond the final mapped byte before startup.
`instructions` transfers this equality to every four-byte little-endian
fetch in any range fully inside the mapped prefix. The symbol table and
the assertion that a named function occupies that range remain external.
`deterministic` compares complete records for fixed, deterministic body,
object and link functions. The functions are parameters. Their implementation,
termination, agreement on language semantics and the ELF extent calculation
are assumptions.

`interfaces` shows that the two extra body versions follow the same two
interface records as the object and that each used version has a library
provider with the same compiler ID. [VersionBlock.lean](VersionBlock.lean)
starts at the two lists of raw records inside each checked envelope.
Successful parsing determines the exact bytes of both lists, including
the canonical short or extended name length and little-endian 64-bit ID.
`linkedBytes` combines this result with the interface and provider theorem.
The compiler ID and the association of the raw block with its file are
assumptions. The theorem does not establish checksum validity.
The JS reader uses the format from compiler/cli/header and the compact
lengths from compiler/encoding. It checks the version block checksum.
It leaves the body payload and machine code opaque. Version IDs are labels,
and two different inputs can have the same interfaces.

In the checkout, run `RATTLE_DIST=.build/dist node --test test-loader.mjs
test-stages.mjs`. The tests cover extra Wasm sections, an incorrect ELF
extent, file and pipe runners, a worker, two-module stage replay, changed
records, V8 memory and both guest modes. The linker still uses `--unproved`.

To check real emitted records from the archive, run

```sh
RATTLE_DIST=. node formal/version-records.mjs >versions.json
python3 formal/version-records.py versions.json --lean lean
```

This runs the two-module compiler and checks the captured body and object
blocks by kernel reduction. The Python wrapper compares the compiler IDs.
Lean checks both record counts, the shared interface prefix and equality
of dependency lists, then rejects an appended byte and exchanged stages.
Library availability is checked separately by the JS stage reader.

## A linked unsigned comparison

[Selection.lean](Selection.lean) models the exact 30-word block at indices
14 through 43 of the baseline `wordmath::larger` symbol. `larger` proves
that the result register holds the unsigned maximum for all pairs of
64-bit inputs after 19 modeled instructions. `projection` ties the carry
and zero tests to the existing interpreter arithmetic model. `loaded`
composes this result with the replayed image and instruction fetch theorem.
Its premise on the ELF words is checked by an implementation test.

From the checkout, run
`RATTLE_DIST=.build/dist node formal/test-symbols.mjs`. This recompiles
the pinned native wordmath source in Wasm, reads symbol ranges with the
lead's native_elf.py, compares the linked words with V8 memory and the
Lean list, and invokes three functions via X7, X6 and the return slot
at X4. A valid Wasm mutation inverts CSINC and changes the application
output for 3 and 2. Shape checks alone accept that changed program.

The model assumes the stack probe succeeded, the FP-relative cells
are disjoint and valid, inputs are in the indicated registers and no
other writer changes the code or frame. It omits the prologue, epilogue,
startup relocations, the caller and other instructions. Its word
interpreter covers the executed paths of this fixed block. The test
binds the source hash and the actual word range outside the kernel.
The complete call paths have a separate proof below.

## Linked calls and returns

[Calls.lean](Calls.lean) models four concrete paths in the linked
wordmath image. Subtraction and multiplication each execute 48 words
including an out-of-line wrapping helper. Unsigned maximum executes 33
words on either path. Each step checks the actual PC against the next
certificate offset. A skipped word, wrong helper target or stale return
address can invalidate that sequence.

For arbitrary 64-bit arguments, initial frame pointer, in-range return
target and old stack cells, the proofs establish the result, return PC,
restored X5, X4 advanced by eight, preserved return slot and preservation
of every modeled cell outside ten scratch slots and the return slot.
`Calls.value` connects the bitvector results to modular arithmetic and
maximum. `Calls.loaded` reads every certified instruction from the replayed
package under the ELF word and extent premises. `Calls.retry` accounts
for retrying a return when its recorded caller changes.

[LoadedCalls.lean](LoadedCalls.lean) checks the same four paths against
executable ranges and four-byte instruction records. `checked` derives
the word equality and file backing for each row from a successful
snapshot check. `calls` uses those facts and the post-growth fetch
theorem to prove the call result and frame properties above. It assumes
a matching build, inspected ELF, accepted package and successful
snapshot checks. The fallback for an absent memory byte is arbitrary.
The proof cannot depend on its value.

The saved ELF replay below reads 162 instruction occurrences across the
four paths, including both helpers. Python associates each offset with
the four bytes taken from the pinned ELF. Lean checks the observed
offsets, order, widths, little-endian words and executable ranges.
The extraction step remains trusted. This does not prove the full JIT
translation of stack operations or indirect calls.

The entry model uses a stack at 64 MiB, a zero stack limit register,
128 MiB memory, and zeroes for unspecified registers. It projects integer
comparisons to the predicates used by these paths. Stack cells are aligned
words in a separate store. No other writer may modify code or the stack.
The model omits faults outside those assumptions, startup, host effects,
and equivalence of the JS and Rust decoders to Lean.

The symbol test above checks the certificates against the ELF, instantiated
memory and actual interpreter traces. It closes each path with a single
synthetic branch in unused guest memory, runs the generated Wasm trace,
compares all integer and SIMD register storage, flags and a stack window,
then changes the return address and checks the interpreter retry. This is a
runtime comparison of the JIT. The call proofs use the modeled instructions.

## Internal branch bytes

A trace can take a wrong continuation and still return a plausible PC
and fuel. Before creating a Wasm instance, `compileLoop` checks serialized
B.cond, CBZ, CBNZ, B and BL fragments at every recorded position. It also
checks the loop entry guard and the full-turn fuel subtraction. The
checker reconstructs canonical bytes independently of the emitter helpers.
A mismatch stops compilation. Coincident conditional successors and plain
B instructions may have zero bytes.

[BranchBytes.lean](BranchBytes.lean) evaluates the condition and register
test fragments with their typed stack models. It decodes both signed
immediates in the exit sequence and checks local assignments and branch
depth. For an accepted conditional fragment, `transfer` proves agreement
with the modeled ARM decision and exact i64 fuel subtraction when the
turn fits. Continuing defers the charge. `covered` applies the result
of the fragment semantics at supplied byte intervals. `link` checks the
return-address write, and `guardAndLap` checks the two fuel operations.

Run from the offline archive.

```sh
node --test test-branches.mjs
node formal/branch-bytes.mjs > branches.log
python3 formal/branch-bytes.py branches.log --lean lean
```

The kernel reads 300 emitted slices and rejects 300 substituted source
instructions. The corpus covers both orientations of each flag and
compare predicate, multibyte charges through 512 and four direct jumps.
The Node tests also invert an earlier branch while retaining a valid
module whose final PC and fuel are plausible.

## Whole trace module layout

Before instantiation, [trace-reader.mjs](../trace-reader.mjs) reads from
byte zero to the final end opcode. It checks the fixed type, import,
function and export sections, canonical code and body sizes, locals,
context loads and stores, loop guard, all guest templates and fuel
accounting. It derives each position from the preceding bytes and
guest words reread from memory. Emitter offsets are diagnostic only.
The reader accepts only this emitter's canonical format, so even a
valid extra custom section or padded length is refused.

[TraceModule.lean](TraceModule.lean) checks the two nested lengths
and fixed module envelope. For any supplied prologue, list of chunks
and epilogue, acceptance implies exact reserialization. The bytes at
each offset computed from preceding chunk lengths equal the specified
chunk, including when neighboring instructions emit nothing. The
`branch` theorem applies the conditional semantics at that position
with the charge derived from the number of preceding instructions.

Run from the offline archive.

```sh
node --test test-trace-reader.mjs
node formal/trace-module.mjs > module.log
python3 formal/trace-module.py module.log --lean lean
```

The two complete mixed modules use CBNZ and B.ne. The kernel checks
the observed bytes against independently specified loads, stores, ADD
instructions, conditional code, guard and lap, and refuses a changed
ADD template in each case. No offsets are sent in this report.

The general theorem takes expected chunks as inputs. It does not
prove their construction from arbitrary guest instructions, that the
JavaScript reader implements the Lean definitions, the state reaching
each predicate, or execution by V8. A common mistake in both sets of
instruction templates can survive the runtime check.

## Register loops from guest file to trace return

[RegisterLoop.lean](RegisterLoop.lean) takes a guest file, byte offset,
instruction count and complete trace module. It supports contiguous
blocks of zero to 511 unshifted 64-bit ADD, SUB, AND, ORR, EOR, MADD,
MSUB, UDIV and SDIV instructions followed by an unconditional B to
the first instruction. The count excludes that final B. No branch
offsets, instruction templates or trace boundaries come from the emitter.

* `loaded` connects all little-endian fetches, including the back edge,
  to the initialized active segment for a file that fits in memory.
* `accepted` derives the complete image, proves the branch preserves LR
  and reaches the head, and locates the register code in the actual bytes.
  For every 64-bit grant, the modeled stack execution takes exactly
  `grant / (count + 1)` turns and returns `grant % (count + 1)`. Local
  zero is updated between turns. Only the final register bank is spilled.
* `resumed` compares that run with direct indexing of the saved register
  array after clearing X31, including aliasing, discarded results and
  zero divisors. It proves the saved suspension balance at offset 784
  stays unchanged. The scheduler reads the trace balance from the return
  value. The interpreter instead publishes its balance in the saved slot.

Run from the offline archive.

```sh
node --test test-register-loop.mjs
node formal/register-loop.mjs > register-loop.log
python3 formal/register-loop.py register-loop.log --lean lean
```

The report carries only three whole images. The kernel checks each
against an independently supplied guest file and refuses a changed file.
The runtime tests compare complete turns with the interpreter, including
the 512-instruction limit, insufficient grants and 1024-turn chunking.
A saved X31 of 37 previously made ORR X0, XZR, XZR yield 37 on resume.
The regressions cover compiler restore and all three scheduler modes.

This is an existence proof for the modeled execution. The fixed prologue
and epilogue bytes are checked, with their effects modeled by `enter`
and `commit`. It assumes the context ABI and instruction selection, and
does not mechanize general Wasm execution, Rust compilation, host calls,
traces with internal branches or agreement with arbitrary Rattle source.

## Mixed arithmetic and conditional exits

[MixedTrace.lean](MixedTrace.lean) checks a guest file, a list of
**guest byte offsets** in execution order and one complete Wasm image.
The offsets can skip instructions or revisit them. They supply the path
recorded by the interpreter. The checker derives the Wasm body itself,
including each charge from the position on that path. It accepts one
to 512 instructions from the register subset above, the flag writers
below, B, B.cond, CBZ and CBNZ (W and X). The last recorded successor
is the head.

* `fetched` and `loaded` bind every recorded fetch to the initialized
  file. Each instruction must be aligned and entirely in bounds.
* `oneTurn` uses the current arithmetic result when evaluating each
  predicate. The reference stops at the first divergent edge. The
  corresponding modeled stack execution skips the suffix and charges
  the executed prefix, including any instructions that emitted no bytes.
* `simulate` repeats this argument until a side exit or an insufficient
  grant, for any 64-bit initial fuel. `accepted` locates the entire
  modeled body inside the module and relates its final spill, fuel and
  PC to the guest result. `unique` proves uniqueness of that reference
  result. For a grant bounded by 1024 turns, `handoff` combines the
  charge with any modeled scheduler tail.

[LinkedTrace.lean](LinkedTrace.lean) connects this result to the ELF
loader. `permitted_iff` requires every word to lie wholly inside one
executable file range. `bytes` proves that all four bytes survive the
prefix copy and modeled growth. `installed` gives the startup branch
destination and mixed-trace agreement for the same initialized memory,
independently of the fallback used for missing bytes. It assumes a
matching build, ready ELF, accepted package, executable offsets and
accepted trace. It does not establish compiler correctness, reachability
from startup, or code stability after guest stores.

Run from the offline archive.

```sh
node --test test-mixed-trace.mjs
node formal/mixed-trace.mjs > mixed.log
python3 formal/mixed-trace.py mixed.log --lean lean
```

The four image checks reject inverted predicates and shortened paths.
The differential test steps the packaged interpreter one instruction
at a time until it first leaves the recorded path. It compares both
the raw module and the chunked wrapper, including all flag values and
condition codes on both recorded successors.

The proof excludes memory, calls, indirect branches and retries. It establishes
a run in the fragment semantics and assumes the fixed context ABI.
Uniqueness applies to the guest reference. Neither V8 execution nor
general Rattle source translation is covered.

## Flag writes inside mixed traces

[FlagWrite.lean](FlagWrite.lean) extends the mixed model with 64-bit
ADDS and SUBS (unshifted registers or a 12-bit immediate optionally
shifted left by 12) and unshifted ANDS registers. CMP, CMN and TST
use the same semantics with the result discarded. The interpreter and
trace each carry the updated NZCV nibble through subsequent arithmetic,
branch decisions, back edges and the final spill.

* `immediateRead` proves signed LEB readback. `Prepare` models operand
  reads and scratch assignments before writing the destination.
* `expressionRun` evaluates the serialized flag expression with typed
  stack operations. The carry comparison uses unsigned less-than for
  addition and unsigned greater-than-or-equal for subtraction. ANDS
  clears C and V and works with arbitrary old scratch values.
* `fits` proves no higher bits are set. `flagRun` covers the flag store
  and optional destination store. `arithmetic` connects the emitted
  fragment to the register and flag updates used by `MixedTrace.oneTurn`.

From the offline archive run

```sh
node --test test-mixed-trace.mjs
node formal/flag-write.mjs > flags.log
python3 formal/flag-write.py flags.log --lean lean
```

The kernel checks four complete images, rejects a changed sign mask
in each and refuses the original images with the guest S bit cleared.
The Node suite compares flags to unbounded arithmetic and follows each
branch in the interpreter, raw module and chunked wrapper. A separate
test runs a valid altered module to show the mask changes PC and fuel.
The model excludes 32-bit flag writes, shifted register operands,
logical immediates, ADC, SBC and explicit reads or writes of NZCV.

## Trace accounting

[Trace.lean](Trace.lean) models the instruction budget in [loops.mjs](../loops.mjs).
For nonempty paths, a branch at index j charges j + 1 instructions. A retry
charges j, leaving that instruction for the interpreter. Under the full-path
entry guard, i64 subtraction is exact. For any finite sequence of modeled
1024-turn chunks and a final exit, remaining fuel plus instructions charged
equals the original budget. A retry at the first instruction can consume zero.
The theorem assumes a valid path and exit classification. It does not prove
the JIT emits that path, restores the right state or always terminates.

The wrapper checks each Wasm return before lending another chunk.
[TraceExit.lean](TraceExit.lean) defines the legal stopping points by
forward execution. For a path of length n, the actual charge modulo n
gives the retry index or the number of instructions through a branch.
A zero residue can mean a final branch with cost n, a retry at the
first word, or a guard stop at the head. The check distinguishes them
using the full resume PC, remaining fuel and recorded instructions.

`sound` and `complete` prove both directions between the arithmetic
test and those stopping points. `branchPC` connects the alternate address
to a modeled conditional branch. `dispatch` derives the scheduler slice
and exact fuel accounting from a history of accepted returns. The
model permits either outcome of a conditional instruction. It cannot
determine the actual predicate from a PC and fuel alone. It assumes
the supplied path and its words, the Wasm invocation and the JS
implementation of the checker. A stale recording bypasses the Wasm
call and consumes no fuel.

[Cache.lean](Cache.lean) models the private recorded words and the
wrapper that calls Wasm. For byte-valued memory the word comparison
succeeds exactly when every byte at every recorded site agrees. A
mismatch returns the entire original state and budget. Unrecorded gaps
can change. `TraceCache.reload` transports validation of consecutive
immediate memory operations to the current memory and page count.

`chunks` lends at most 1,024 laps per invocation, checks the returned
context, and continues only on zero remainder at the recorded head.
`checked` derives the trace history from a successful wrapper return.
`turn` connects either a hit or a stale return to scheduler accounting.
`retained` requires every loan on matching code to write only through
the modeled guarded stores. It proves the code still matches at the
end. The model assumes no external writes during a call and treats the
Wasm invocation itself as a parameter. It does not prove arbitrary JIT
instructions or the JavaScript implementation of the wrapper.

Run from the extracted archive.

```sh
node formal/cache.mjs > cache.log
python3 formal/cache.py cache.log --lean lean
```

The fixture flips each bit of four noncontiguous instructions before
and after growth. It also checks gap edits, a store retry that becomes
valid after growth, and grants up to the unsigned 64-bit maximum.
Lean checks the wrapper against raw grant, remainder, PC and counter
observations for a countdown path. It checks both the final balance
and the number of calls, then rejects altered grants and PCs. The
interpreter comparison covers the suspended register state separately.

[ContextExit.lean](ContextExit.lean) adds the returned registers and flags.
The wrapper checks the last charged conditional on both outcomes,
including a complete turn that stops for insufficient fuel. It checks
the full X register or low W word for CBZ and CBNZ and treats register
31 as zero. The model connects this decision to the Wasm predicate
fragments and the branch transfer. A retry requires a different
indirect destination, an invalid memory range or a store intersecting
the recorded code interval. The address check uses the original base,
including post-indexed accesses, before any narrowing or writeback.

These checks assume the returned state reflects execution up to the
decision. They cannot establish that earlier operations produced that
state or that every earlier branch in a long trace was correct.

Run from the extracted archive with the same Lean version as below.

```sh
node --test test-dispatch.mjs
node formal/exits.mjs > exits.json
python3 formal/exits.py exits.json --lean lean
```

The report compares raw Wasm returns against interpreter prefixes and
checks 48 observed handoffs, 48 changed PCs and 28 inconsistent contexts
in the kernel. The Node suite checks wrong charges and addresses, tests
256 inverted predicates in valid Wasm, and enumerates forward stopping
points independently of the remainder calculation.

Run `node --test test-loops.mjs` after building the VM. The side-exit test
compares registers, flags and PC with interpreted prefixes and checks
countdown loops on both sides of the chunk boundary.

## ARM64 integer flags

[Flags.lean](Flags.lean) compares the 64-bit ADDS and SUBS arithmetic in
[vm.rs](../vm.rs) and [loops.mjs](../loops.mjs). For any two input words
the modeled interpreter returns the same wrapped result and packed NZCV
flags as the modeled trace. Both agree with sign, zero, carry or no borrow
and the signed overflow rule. The subtraction proof covers the interpreter's
complemented second operand and carry-in. The proof uses Lean's kernel
without native evaluation.

The arithmetic lemma assumes decoded operands. The lemma does
not cover ADC, SBC, 32-bit operations, register selection, instruction
fetch or the correctness of the generated trace bytes. The loop tests
exercise actual interpreter and generated trace code on 98 boundary
cases against unbounded integer arithmetic, including MRS readback.

## Conditional branches and selects

[Conditions.lean](Conditions.lean) interprets the exact Wasm predicate
fragments for all 16 condition codes. For each NZCV nibble and every
initial operand stack, the fragment pushes the specified i32 truth
value and preserves the previous stack. The model treats comparison
results as booleans and limits local 32 to zero-extended four-bit flags.
Both AL and NV are unconditional.

Run both the Lean check above and `node --test test-loops.mjs`. The latter
compares the current emitter output to the proof literals and runs the
interpreter and JIT on CSEL followed by a forward or backward B.cond.
Independent masks check the decision, register state, fuel and next PC.
The theorem ends at the predicate result. The surrounding ARM64 decode,
branch target, trace side exit and select are covered by execution tests.

## Branch targets and side exits

[Branches.lean](Branches.lean) starts with the instruction field shifted
to bit zero. For any wasm32 PC, it proves the 19-bit and 26-bit signed
offset calculations agree with architectural sign extension. It also
checks the integer range for exact JavaScript arithmetic and the guest's
64-bit wrapping result. The direct-branch model refuses a wrong successor
and sets the link register to PC + 4 for BL. The conditional model takes
the predicate as an input. For either recorded successor it computes the
correct next PC and charges the executed prefix on divergence. When both
successors coincide it continues without an early exit.

The signed LEB theorem covers the modeled conditional exit immediate
and preserves the following bytes. The resume theorem checks the full
four-byte fetch interval against the memory size at resume, prior to
narrowing. A branch can set a PC that faults on the next fetch. Trace
recording is narrower than interpreter execution and accepts aligned
addresses from 0x400000, while the interpreter's address floor is 0x200000.

The target theorems take the opcode, operands and predicate as inputs.
They do not verify the JS or Rust implementations or decode the
complete trace. Run `node --test test-loops.mjs` for
execution checks including wraparound, memory growth, stale destinations,
equal successors, direct calls and 32-bit versus 64-bit zero tests.

## Compare and branch

The Compare namespace in [Branches.lean](Branches.lean) starts with a
raw 32-bit word. It checks the CBZ/CBNZ classifier against bits 30–25,
extracts the width, operation, displacement field and register number,
and rejects other opcodes in this classifier. Its byte table contains
the 128 predicate fragments captured from the emitter. The stack model
executes local.get, i64.const zero, i32.wrap_i64 and the two eqz instructions.
Local zero is fuel. Register 31 always reads as zero.

`Compare.refinement` proves that each accepted predicate pushes exactly
i32 zero or one over any initial stack and register values.
`Compare.branch` composes this with the conditional transfer model for
a valid predicted successor. It gives the guest PC and the instruction
count charged on a side exit. A continued trace defers that charge.
This assumes the register locals have already been loaded correctly.

Run both the Lean audit and `node --test test-loops.mjs`. The Node tests
compare the live emitter with the table across all top bytes and registers
and five displacement fields. They check both predictions in both engines
and use five register patterns to distinguish all 32 sources in V8.
The Lean controls replace the CBZ W0 fragment with a valid CBZ X0
fragment and require the byte equality to fail.
The surrounding trace prologue, exit encoding and epilogue are outside
the predicate proof.

## Compiler, loader, loop and host composition

The offline archive includes the 346-theorem audit and its 225 controls.
From its root run `python3 formal/controls.py --boundary-only --lean lean`
with Python 3.10+ and Lean 4.37.1. Run `node --test test-mixed-trace.mjs test-register-loop.mjs test-trace-reader.mjs test-branches.mjs test-dispatch.mjs test-object.mjs test-scheduler.mjs test-layout.mjs test-registers.mjs test-memory.mjs formal/test-boundary.mjs`
from the same directory. Packaging checks the VM bytes and inlined compiler driver, object reader, host, device, scheduler
and loop bodies against the CLI. Run the linked symbol check with
`RATTLE_DIST=. node formal/test-symbols.mjs`. The remaining Node source tests in this
document refer to the full checkout.

In the repository, run the Lean and control commands above with the original leaves.wasm.
The driver combines Package, Branches, Trace and Flags with
[Boundary.lean](Boundary.lean), [Scheduler.lean](Scheduler.lean),
[Dispatch.lean](Dispatch.lean), [TraceExit.lean](TraceExit.lean), [ContextExit.lean](ContextExit.lean), [BranchBytes.lean](BranchBytes.lean), [Session.lean](Session.lean),
[Replay.lean](Replay.lean), [Selection.lean](Selection.lean), [Calls.lean](Calls.lean), [Registers.lean](Registers.lean), [Stack.lean](Stack.lean), [Segments.lean](Segments.lean), [Elf.lean](Elf.lean), [Relocation.lean](Relocation.lean), [ObjectFile.lean](ObjectFile.lean) and
[Memory.lean](Memory.lean) plus [VectorIO.lean](VectorIO.lean) and
[Multiply.lean](Multiply.lean) with [VersionBlock.lean](VersionBlock.lean)
in a temporary translation unit. It
requires 326 named theorem dependency reports, rejects unexpected axioms
and treats warnings as errors. The negative run requires 210 separate
false-proposition diagnostics at the added declarations. Crashes,
timeouts and parse errors fail the controls.

* `Checkpoint.restore` and `edits` show that saving only nonzero pages
  and restoring into fresh zero-filled memory preserves the page list
  for every edit, descriptor counter and allocation cursor. This assumes
  the same suspended compiler state before observing sources. It leaves
  the safety of choosing that checkpoint and compiler determinism open.
* `Boundary.entry` uses the package initialization proof and the signed
  imm26 proof. Given the accepted file bounds, it relates every byte of
  the first instruction to the linked file. `literal` shows that signed
  i32.const encoding recovers every unsigned 32-bit address and keeps
  the following instruction bytes. The previous unsigned encoding
  decoded 0x08000000 as a negative address.
* `Frame.arithmetic`, `sequence` and `writeback` interpret the emitted
  local.get, i64.const, add/sub and local.set fragments for non-flag-setting
  64-bit ADD/SUB immediates. They include shifted immediates, zero register
  semantics, wraparound and aliases. A bank maps aligned byte offsets to
  words. Its fuel local and all offsets outside X0 through X30 are
  preserved. This is the Rattle VM register convention, including X31.
* `Linked.block` combines segment initialization, instruction fetch,
  arithmetic lowering, register writeback, branch target and exact fuel
  subtraction for a nonempty block of up to 511 such instructions with a
  final B to the head. It establishes one complete turn. It assumes the
  selected file region has those instruction classes and enough fuel.
* `Countdown.iterations` and `observable` let each turn independently
  select the arithmetic interpreter or trace model. The CBNZ predicate
  uses Compare.step on the raw word. Starting with X1 zero and X3 positive,
  the result is unique, consumes three instructions per turn and yields
  the low byte of the initial count on stdout and exit. The model starts
  at the loop head. The six setup instructions, STRB, call adapter and
  exit sequence are exercised by V8 and abstracted by the input state
  and finish function. The control-flow relation covers complete turns.
* `Boundary.output` and `Streams.delivery` establish the shared output
  limit and ordering on each stream for arbitrary interleavings of
  bounds-checked writes. Failure models no successful return. Previously
  published bytes from a pipe cannot be rolled back.

From port-macos/wasm with the Rust interpreter in .build/vm.wasm run

```sh
node --test formal/test-boundary.mjs
node formal/test-package.mjs
node --test --test-concurrency=1 test-loops.mjs test-vm.mjs
RATTLE_DIST=.build/dist node --test --test-concurrency=1 test-session.mjs test-runtime.mjs
```

The boundary suite runs a linked ABI fixture with backward entry, exact
and insufficient fuel, output limits and a hot loop. It tests LDRSW on
both sides of 128 MiB, compares complete emitted Wasm against a separate
encoder for 4,096 register/shift/opcode combinations, compares V8 state
against vm.rs, and mutates saved memory between restores. These are
implementation checks. The Lean arithmetic proof reads each fragment
separately and models register transfers, without decoding the complete
Wasm module or proving the JS implementation.

## Compiler session

`Session.restart` models an adaptive sequence of library reads followed by
a suspension before observing the source tree. It ties sparse replay to
the same cold computation for any deterministic continuation, including
diagnostics. `Session.builds` extends this to a list of object-and-link
requests with a single cached result. A rejected build may leave the
previous entry intact. The control with two requests mapped to one key
shows why the theorem needs distinct inputs to have distinct keys.

`Session.equal` proves that comparing the root, mode, ordered paths
and file bytes is equivalent to equality of the complete request.
`Session.direct` and `Session.exactSession` show that exact reuse and
checkpoint restoration preserve cold results over any finite history,
including failures. These theorems require no digest assumption for the
in-memory application cache. The host retains one private source copy.
The model assumes a fixed library, immutable copies, exact string and byte
comparison, source-independent prefix selection for identical arguments
and a deterministic continuation. It does not prove every compiler prefix
has this shape or that JS snapshots include every observable host effect.
Check-only requests and disk caching are outside the result.
Run `node --test --test-name-pattern='in-memory hits' test-session.mjs`
with RATTLE_DIST pointing at the CLI directory for a concrete check.

The result preserves the cold compiler's behavior,
including any compiler errors.

### When the compiler can save

[Prefix.lean](Prefix.lean) models the compiler host with an immutable
library and no mounted devices. The host considers only explicitly listed
syscalls before the first source lookup. It refuses to save after a clock
read, access to standard streams, a writable open, mutation, or an
unclassified operation. A positional stdin read can change guest memory
even if the input cursor stays zero. A clock read can leave every
descriptor untouched.

`PrefixGuard.disabled` and `scan` prove that the observer can keep
running after disqualification without ever saving a later prefix.
`first` and `independent` show that an observed save has only stable
earlier steps and that a cold walk reaches the same snapshot with new
inputs. `lookup` connects that walk to the restored syscall. These proofs
assume that the listed local steps depend only on guest state and the
fixed kit, and that the host reports source lookups and its clean state
accurately. They do not verify the JavaScript implementation, numeric
conversion or host path resolution.

The replay below checks 2,048 decisions against Lean using the actual
host function for syscall numbers 0 through 511 on two descriptor classes
and the low ten bits of open flags. The guest also exercises the clock,
positional stdin and ordinary stdin before its first source lookup.

### The pending lookup

[Restart.lean](Restart.lean) models the compiler's single-threaded mode 1
checkpoint and mode 2 entry. The first 2 MiB come from the new instance.
Above that boundary, absolute reads of the saved pages agree with the
original bytes, including the entire register context and the instruction
at the saved PC. Entry clears X31 and clamps fuel. The pending lookup
consumes one instruction, writes the return value to X0, and sets X30 and
PC to the following instruction. The original descriptor counter and
allocation cursor accompany the six arguments to the current host.

`Restart.session` composes that step with the prefix traversal and exact
cache. It assumes a clean checkpoint for each requested input, a fixed
library and argument convention, zero-filled fresh guest pages, sufficient
fuel and a deterministic host and continuation. In particular, it does
not prove source independence of arbitrary compiler prefixes, host
filesystem semantics, preservation of live descriptors, or that every
instruction of vm.rs implements the model. The theorem compares results
to the cold compiler, which can itself produce incorrect code.

Run from the extracted offline archive with Lean 4.37.1 on PATH.

```sh
node formal/restart.mjs > restart.log
python3 formal/restart.py restart.log --lean lean
node formal/session-edits.mjs cold > cold.log
node formal/session-edits.mjs warm > warm.log
cmp cold.log warm.log
```

The guest fixture replays openat, newfstatat and statx with edited,
missing and restored files, checks a one-instruction shortfall and
rejects saving with a live library descriptor or write flags. Lean reads
the captured 792-byte contexts to check the argument registers, X12,
X30, X31, PC and fuel. The compiler fixture edits a second module in place
from 12345 to a type error and then to 54321. It compares artifact and
diagnostic hashes and runs both successful programs with acceleration
enabled and disabled.

## Scheduling and exclusive access

`Scheduler.fifo` and `move` select the first n eligible sleepers in
insertion order. The remaining queue is a subsequence, and both queues
together preserve all thread IDs. `reachable` proves uniqueness, the live
count and the 64-thread bound for histories from the initial thread.
Eligibility is a predicate fixed for a batch, such as a matching address
or an expired deadline at one clock reading.

`handoff` proves equivalence of the numerical event guard and the possible
index and fuel equations at each vm.rs suspension site. It assumes a
positive initial quantum. A closed trace needs one through 512 recorded
instructions and fuel left to observe the return to its head. Recording
can also abort without spending fuel. `shared` and `preemption` account
for charges across nested returns and dispatches, assuming a strictly
progressing first return and nonincreasing fuel thereafter. `narrow`
specifies the low byte and word used before JS number conversion.
`Dispatch.turn` derives the progress condition for a normal interpreter
entry and composes the index equations and `Trace.Chunks` with the shared
budget recurrence. It allows any finite sequence of interpreter segments
and compiled chunks within a dispatch. This proves accounting conditional
on the modeled returns, without proving the emitted instruction sequence.

[Recording.lean](Recording.lean) derives the mode-5 suspension from an
executable recorder. Given a shared step and private recording buffer,
the charged prefix reaches the ordinary interpreter state and records
each pre-step PC. Scheduling calls charge one step. Exhausting fuel
stops before testing closure. With fuel left, closure takes priority
over the 512-entry cap. A completed tape therefore contains the head
exactly once, in slot zero, and resumes at that full-width address.
The scheduler declines concatenated laps. `Recording.turn` composes a
hot branch, the recording, checked trace grants, later segments and
the remaining schedule into the process budget equation. It assumes
the trace return history for the recorded length and head. It does not
derive the shared step from Rust, prove that guest writes cannot alias
the tape, or establish semantics of arbitrary compiled trace bodies.

Run the following from the extracted archive.

```sh
node formal/recording.mjs > record.log
python3 formal/recording.py record.log --lean lean
node --test test-dispatch.mjs
```

The fixture compares 1,560 runs with ordinary execution over lengths
1 through 513, including calls, low targets and exact exhaustion. It
checks 518 JIT continuations, two invalid starting addresses and a
sentinel beyond the tape. Lean replays 21 observed event, length, fuel
and PC tuples using a straight-line transition with a final transfer.
The executable comparisons cover register and flag bytes separately.

`Monitor.singleUse` covers address and width matching and clearing.
`Monitor.linear` proves that one shared 64-bit cell equals its initial
value plus the count of successful increments modulo 2^64. It assumes
load/add, store and clear steps on that cell with a single reservation.
The model excludes unrelated writes, native parallelism and weak memory.
It makes no fairness or wall-clock progress claim. The Lean definitions
do not extract the Rust interpreter or the JavaScript queues.

Run `node --test test-scheduler.mjs` with the built VM. The suite compares
scripted calls to a separate wake oracle, rejects malformed handoffs and
runs actual guest instructions across preemption. From the checkout,
`RATTLE_DIST=.build/dist node --test test-edits.mjs` uses the native
word benchmark to compare diagnostics, cold and warm packages and both
guest execution paths. It requires Python and the sibling linux-arm64
directory. This comparison cannot establish general compiler correctness.

## Trust boundary

These are hand-written models of a Wasm subset. Their agreement with
the Wasm standard and V8, the Rattle source extractor, the transcription
of the contracts, proof drivers and proof kernels remain trusted. No
general source parser, JavaScript emitter implementation, ELF loader,
ARM64 interpreter, trace compiler, syscall host, or x86 translation is
proved here. The CLI's source proof receipts do not establish those links.


## Integer memory access

[Memory.lean](Memory.lean) models immediate integer accesses in the loop
compiler. `Access.signed` proves the five signed-load instruction sequences
implement the corresponding signed integer cast for every 64-bit input.
A W destination zeroes the upper half after sign extension to 32 bits.
The proof assumes the same low bytes at the effective address.

For 64 to 65536 memory32 pages and widths 1 to 8, `narrow` shows that
the unsigned range guard admits exactly the accesses above or at 4 MiB
whose last byte fits, with no address loss at i32.wrap_i64. The interpreter
also permits the region from 2 to 4 MiB. A JIT retry need not fault.
`overlap` characterizes the store guard by a shared byte with the trace's
bounding interval. `code` preserves each four-byte instruction fetch
inside that interval under a permitted little-endian store. `writeback`
models pre-index, post-index and unchanged bases, including a retry with
the original base. `retry` uses Trace.Run to account for the prefix and
one interpreter instruction.

[MemoryGuard.lean](MemoryGuard.lean) reads the emitted guard starting
after the effective address is stored in local 36. It checks the two
unsigned address comparisons, memory index, zero extension, page shift,
width subtraction, optional store overlap test and retry block. The
retry PC and prefix charge are decoded from signed LEB immediates.

* `decision` relates the decoded guard to the range and overlap tests for
  any 64-bit address and 64 through 65,536 memory pages.
* `proceed` proves that narrowing loses no bits, the whole access fits,
  and a modeled store preserves every instruction word in the trace range.
* `handoff` returns the retry PC and charges the prefix only, leaving
  enough fuel for the interpreter to execute the pending instruction.
* `interpreter` classifies retries. In addition to interpreter faults,
  the JIT retries addresses from 2 MiB up to 4 MiB and stores that overlap
  the recorded code range. The interpreter can perform valid low accesses.

Run from the offline archive with Lean 4.37.1.

```sh
node formal/memory-guard.mjs > guards.log
python3 formal/memory-guard.py guards.log --lean lean
node --test test-memory.mjs
```

The recorder uses the separate trace reader to locate 91 slices, covering
13 load/store forms at seven prefix lengths. The reader rejects 91
Wasm-valid signed comparison substitutions. Lean checks both sets.
The test also compares interpreter-only execution with JIT retry and
interpreter resumption for all 26 pre/post-index forms at 0x3fffff.
The proof assumes a valid module, correct slice boundaries and supplied
width, trace range, PC and position. It models the recognized operations
as a group. It does not prove address generation, the surrounding code,
or general equivalence of Wasm execution and the model.

### Effective addresses and trace reuse

[Address.lean](Address.lean) starts from a raw guest word and three
consecutive Wasm slices for the address, guard and base update through
`i32.wrap_i64`. It extracts the operation, width, register, indexing
mode and displacement. `displacement` relates the signed imm9 field to
the interpreter's shift computation and the scaled imm12 to a byte
offset. `execute` gives the effective address and complete updated
register bank on success, or the original bank and retry PC and charge.
`resume` connects the retry to the shared fuel model.

The model follows this interpreter's convention for register 31 and
rejects indexed writeback to it. `storeValue` handles an aliased store
source using the updated base. These conventions describe the software
interpreter and make no claim about hardware behavior for constrained
encodings. `stable` applies the store model to this address and value.
`history` preserves recorded fetches across any finite sequence of
admitted stores sharing the protected range. `reuse` transports an
existing mixed-trace agreement through such a sequence. Other writers,
including host calls and interpreter retries, require separate handling.

```sh
node formal/address.mjs > address.log
python3 formal/address.py address.log --lean lean
node --test test-memory.mjs
```

### Repeated calls from the cache wrapper

[LoopChunks.lean](LoopChunks.lean) extends the bounded return proof
to arbitrary natural fuel. For an accepted memory loop and a matching
snapshot, `refinement` proves that the modeled wrapper returns successfully
and agrees with one uninterrupted execution of the reference interpreter
on remaining fuel, PC, X0–X30 and all bytes at or above 4 MiB. It also
derives the charge history and preservation of the snapshot. `execute`
covers the stale path, which returns the original state and fuel.

The proof splits execution at 1,024-lap boundaries. A retry leaves a
positive balance, while a fully consumed chunk ends at the head. The
next call reloads registers from the spilled bytes. Guest reads, writes
and instruction fetches cannot observe differences in private context
memory. This result uses the memory-loop instruction model and frame
convention below, with a fixed memory size and no outside writes. It
does not establish equivalence for mixed loops or machine code in V8.

```sh
node formal/chunks.mjs > observed.log
python3 formal/chunks.py observed.log --lean lean
```

The test observes grants to the real Wasm export during 36 wrapper
runs and compares them with raw calls and interpreter prefixes. It
also checks 72 stale entries and six post-index stores that reach
the code boundary. Lean replays the 36 load histories using the
post-index address formula and return predicate, rejecting 108 changes
to the final balance, base register or number of calls.

### Checking the return of a memory loop

[LoopReturn.lean](LoopReturn.lean) proves that the modeled host return
checker accepts a bounded invocation of a checked memory loop. Given a
matching cache image, a valid page count and a grant of at most 1,024
laps, `checked` derives the check from the body execution, spill and
charged prefix. The returned i64 is nonnegative. The PC comes from the
same byte reader used by restart. The proof distinguishes a short grant
from a retry at the head, recovers the retry row after any completed
laps, and connects the failed access to the spilled base register,
addressing mode, bounds and code overlap test.

This is a completeness result for the modeled predicate. It inherits
the frame and body assumptions below. Acceptance alone does not prove
that an arbitrary return is correct. The theorem does not cover mixed
traces, a JavaScript implementation proof or V8 internals.

```sh
node formal/loop-return.mjs > returns.log
python3 formal/loop-return.py returns.log --lean lean
```

Nine raw V8 returns are compared with the interpreter for the charged
prefix. The checker replays X1, flags and PC bytes for these paths,
including a post-indexed load that retries after three full laps.
Both checkers reject nine excessive balances, nine altered high PC
bytes and six substituted retry bases.

### Register entry and spill

[ContextFrame.lean](ContextFrame.lean) connects the repeated memory
loop model below to little-endian byte memory. `complete` splits the
canonical module at the guard and lap, proves entry reads X0–X30,
and proves the spill writes the result registers, the full 32-bit
flags field and the low 64 bits of the next PC. The remaining fuel
is returned in local 0. Body stores preserve all bytes below 4 MiB.
The spill leaves X31, vector slots, padding and the saved fuel slot
untouched and preserves the body's guest memory.

This uses empty-stack instruction groups with the private context
mapped, and an explicit convention for passing the body's result
to the suffix. The proof does not derive that convention from a
general Wasm small-step semantics or cover concurrent host writes.

```sh
node formal/context-frame.mjs > frame.log
python3 formal/context-frame.py frame.log --lean lean
```

The fixture stores all 31 registers and replaces them from memory.
It compares raw V8 and the cache wrapper with independent byte edits
for short fuel, two complete grants, a retry after 15 stores and a
high address that would alias after truncation. Both changed operands
pass Wasm validation, produce wrong register results and fail the trace
reader. Lean checks the observed entry and exit blocks and rejects the
two changes. The 62 body operations in this fixture are tested in V8.

### Repeated memory loops

[MemoryLoop.lean](MemoryLoop.lean) covers a contiguous sequence of
immediate loads and stores followed by a direct branch to the head.
`verified` binds the guest backedge, canonical module envelope, body
fragments, i64 entry guard, lap subtraction, retry charge, final state
and store history for one loan. A retry leaves the faulting instruction
for the interpreter and preserves the effects of preceding operations.
The induction uses the latest memory at each guest fetch. `cached`
derives preservation of the entire recorded range across a successful
sequence of checked grants, including the final branch. In this class
the store history follows from execution of the validated fragments.

The execution model starts with the guest register bank and byte memory.
It assumes correct context entry and spill, the supplied page count,
private code metadata and no external writes during the invocation.
It uses the project's fragment semantics and guard decoder. It does
not verify V8, arbitrary mixed traces or acceptance of every possible
return by the JavaScript checker.

From the extracted archive run

```sh
node formal/memory-loop.mjs > images.log
python3 formal/memory-loop.py images.log --lean lean
```

The three complete modules exercise unaligned data, dependent signed
loads, writeback, memory growth and multi-chunk retries. The fixture
compares raw V8, the cache wrapper and interpreter state. Lean checks
each whole image, six projected returns (fuel, PC, X0–X6 and two data
words), six altered balances, 18 valid Wasm operand mutations and three
changed guest backedges.

### Complete immediate loads and stores

[Transfer.lean](Transfer.lean) checks the remaining memory opcode,
alignment, offset, store source and load assignment or drop. The
`complete` theorem combines these operations with the effective address
and retry proof. The accepted parts must concatenate to the whole
recorded instruction fragment. The modeled result is the updated
register bank and byte memory or a retry with the original state.

`written` equates a recursive little-endian byte writer to the guest
store range formula, including every byte outside the range. `readAfter`
proves that a same-width reload yields the residue modulo 256 raised
to the byte count, at any alignment. Both models use the same
little-endian reader. Signed loads use the separate `Access.signed`
result. The decoder and opcode semantics are hand-written.

`sequence` compares any finite consecutive list of accepted accesses
with a guest that fetches each next instruction from the latest memory.
`preserved` and `retained` justify validating the list against the initial
image even when stores update subsequent load data. The first retry
stops both executions. The model assumes a common protected range,
fixed memory size, initialized locals, valid module and sufficient
entry fuel. It excludes interleaved host writes and other instruction
classes, including the closing branch and spill code.

The commands above check 364 complete fragments and reject 364 changed
bases and 364 shifted memory offsets. A six-access example exercises
post-indexing, signed byte reload, halfword round trip and a dependent
64-bit store/load. The proof driver also changes the final guest load
destination and requires rejection. Runtime tests compare both engines
for every byte value with and without an early store retry. They also
cover aliases, wrapping retries and 4,097 data stores followed by a
crossing store that changes cached code. The report relies on the
recorder and independent trace reader for module and fragment boundaries.

### Memory execution tests

Run `node --test test-memory.mjs` to exercise both implementations, compare
75 emitted load suffixes against the Lean table and check a valid unsigned
opcode mutation. The suffix check samples registers and immediates. It
does not prove either decoder, the Rust build, trace formation, V8, or
equivalence of arbitrary programs. The model excludes register aliasing
with writeback, SP semantics, concurrent modification and host calls.

`Access.gather` and `Access.transfer` compose a signed load with a modeled
eight-byte STR and two successful output slices. For any split and either
stream, concatenation gives exactly the little-endian bytes of the signed
cast. The model assumes valid descriptors and ranges, complete copies and
no intervening writes. It starts with the input word already in memory.
The linked guest in `formal/test-boundary.mjs` also exercises readv from
buffered stdin, 8193 loop iterations, writev split after three bytes and
exit. It checks all eight output bytes and the exit byte on both engines.
Short reads, device errors and syscall decoding remain outside the theorem.


## Partial vector I/O

[VectorIO.lean](VectorIO.lean) describes a snapshot of a guest request.
Each segment specifies the requested bytes and the result the device
would return if called. Successful transfers must copy the leading bytes
and report no more than requested. Under those assumptions,
`VectorIO.accounting` and `exactBytes` prove that the reported count selects
exactly the bytes transferred, in order, across arbitrary finite vectors.
An error before progress returns errno. A later error returns the completed
count. Empty entries do not call the device. A live input operation stops
after its first nonempty entry. The descriptor lemma covers every byte of
each 16-byte entry in a snapshot that fits in linear memory.

The model assumes correct decoding of each descriptor, the same entry
memory, and a device that honors its count. It does not model timeouts,
kernel buffering, concurrent changes to file contents or host exceptions.
An output limit exception still aborts the run.

Run these from the archive root or the source directory.

```sh
node formal/vector.mjs >observed.json
python3 formal/vector.py observed.json --lean lean
node --test formal/test-boundary.mjs
```

The first two commands check 72 actual counts and byte sequences against
the Lean definitions by kernel reduction. The linked tests exercise guest
readv and writev, descriptor overlap, short input, errors and a local TCP
peer waiting for an echo. A separate seeded comparison checks 4096 callback
sequences including empty entries, EOF, both short reads and short writes,
and failures after progress. These examples connect the implementations
to the model without proving a translation from JavaScript.


## Unsigned high product

[Multiply.lean](Multiply.lean) proves the two-carry decomposition of the
upper 64 bits of a 64 by 64 unsigned product. The implementation uses
four Wasm i64 multiplies, splitting each input into two 32-bit limbs.
`Multiply.bounds` bounds both cross-term accumulators. `refinement`
accounts for wrapping multiplication and addition. `invoice` evaluates
the concrete Wasm fragment for instruction 0x9bc17c11 for every pair of
unsigned 64-bit inputs and every initial value of scratch local 35.

Run `node --test test-memory.mjs` to match those bytes in a real trace
and reject a valid change from addition to subtraction. The differential
test uses arbitrary-precision multiplication on limb boundaries and seeded
inputs with seven register layouts. This does not prove the trace decoder,
all register selections, the guest compiler's decision to emit UMULH,
or the behavior of a complete invoice program.

The four-module functional test uses the native team's invoice generator
and integer oracle. From the extracted archive run
`RATTLE_DIST=. node --test test-invoice.mjs`. Add `RATTLE_COMPARE_COLD=1`
for an additional uncached compilation of each request. Each successful
build must execute the expected output in both modes and demonstrate
positive JIT instruction coverage when enabled. The test also checks the
location of errors, subsequent repairs, an unchanged input, invalid data
and edits spanning two rounds. Allow several minutes.

## Register sequences

[Registers.lean](Registers.lean) decodes unshifted 64-bit ADD, SUB, AND,
ORR, EOR, MADD, MSUB, UDIV and SDIV without flag writes. For any list
that decodes, any initial register context and any fuel word, `decoded`
proves that committing the resulting Wasm locals gives the same bank as
folding the ARM steps. `sequence` also preserves local zero before the
loop charges fuel. The proof includes aliases, zero sources, discarded
destinations and unchanged cells outside the register area.

The model evaluates typed Wasm expressions. It treats division by zero
and signed MIN / −1 as traps in the underlying Wasm operators. `safe`
proves that the generated branches never take those paths. `quotient`
composes UDIV, MSUB and MOV for divisor X1 and proves both quotient and
remainder for arbitrary inputs. This covers the low-word arithmetic in
the native division fast path. It excludes its dispatch and wide division.

Run `node --test test-registers.mjs` with the packaged interpreter.
The test compares 131 kernel-checked bytes for eleven words against
the emitted loop, using an equal-length NOP path to check the surrounding
function. It compares the interpreter, JIT and a BigInt oracle on boundary
values and seeded traces, and distinguishes a valid div_s substitution.
The byte comparison is a concrete regression test. The general theorem
assumes the modeled decoder, expression semantics and register layout.
A general proof of the JavaScript emitter, binary decoding, Rust interpreter,
engine and host remains open.

### Checking individual emitted bodies

[Stack.lean](Stack.lean) defines a byte-level relation for a restricted
core Wasm instruction stream. It models operands in stack order, requires
a well-typed unselected branch, and consumes each result with local.set.
`RegisterStack.sound` proves that any word list and byte list accepted
by `RegisterStack.check` have a run preserving the incoming stack and
fuel and committing the ARM result. The checker compares the entire body
against a canonical encoding. It rejects unsupported words, other valid
encodings and extra bytes. This is an existence theorem in the restricted
semantics. It does not establish uniqueness under a general Wasm parser.

From the extracted archive or checkout with Lean 4.37.1 available, run

```sh
node formal/registers.mjs > register-bodies.json
python3 formal/registers.py register-bodies.json
```

The recorder validates 32 modules in V8 and compares the prologue and
epilogue of each function to an equal-length NOP trace. The Python tool
reconstructs all 288 guest words independently. Lean checks the extracted
bodies and rejects the valid signedness mutation. Every source, destination
and accumulator position rotates through all registers for each applicable
operation. The recorder, shell extraction, surrounding loop, memory import,
PC and fuel accounting outside the body are outside this theorem.

## Linked segments and register execution

[Segments.lean](Segments.lean) starts with decoded PT_LOAD entries in
program-header order. The host copies one contiguous file prefix into
zero-initialized Wasm memory. An earlier segment's BSS can fall inside
that prefix. The scan therefore checks each gap between file ranges for
zero bytes and requires the next segment to start beyond the previous
memory extent. The last segment may have nonzero symbol table bytes after
its file range. Those bytes stay outside the prefix.

For any accepted list, `extent` bounds the file ranges and proves zero
contents of each copied part of a zero-fill tail. `mapped` composes this
with `Replay.loadedImage` for every byte in every load, including BSS.
`translated` transfers an accepted register fragment from the linked ELF
to a run of the same Wasm bytes against the words fetched after loading.
It requires the entire instruction range in a file-backed executable
segment. The conclusions concern initial memory before guest writes.

`productStep` connects the actual multiply instruction from the linked
helper to the call model for arbitrary register inputs. Run
`RATTLE_DIST=. node formal/test-symbols.mjs` in the archive. The test
replaces that word by a NOP on a copy, compares both function bodies,
then runs a valid i64.add mutation and requires the wrong answer for
3 × 2. Run `node --test test-layout.mjs` for producer and consumer checks.

Agreement with the JavaScript ELF reader, linkage to source, actual
trace selection, and the Wasm engine remain assumptions. The proofs do
not give a general correspondence for the non-register parts of the call.

## ELF readback

[Elf.lean](Elf.lean) decodes little-endian fields in the raw ELF64
header and program table. It filters PT_LOAD entries, including each
execute bit. Given a successful inspection with the whole table inside
the copied range, `readback` proves that truncation to that range yields
the identical directory and load extent. `readyPrefix` carries the
executable stub and destination checks across the same truncation.
`startup` connects these premises and package acceptance to the
instruction fetched at the signed branch destination in initial memory.

Run the following in the offline archive to check an actual compiler
output, including its non-load records.

```sh
dir=$(mktemp -d)
RATTLE_DIST=. node formal/test-symbols.mjs --elf-out "$dir/guest.elf" --object-out "$dir/app.object" > "$dir/symbols.log"
python3 formal/elf.py "$dir/symbols.log" --elf "$dir/guest.elf" --object "$dir/app.object"
```

The recorder compares initialized memory with the ELF before entering
the guest, checks padding and zero-fill and exports the header and
eight bytes of startup code. Python independently decodes the fields
and checks executable ranges. Lean checks the observed directory and
branch equation. The report reader pins the baseline ELF digest and
replays `LinkedTrace.permitted` in Lean for all 118 reported word
locations in difference, product and larger. This checks executable
coverage only. The complete functions include memory and call operations
outside the mixed-trace checker. Python reads the saved ELF and checks the
digest, directory, startup bytes, symbol extents and relocated call
before Lean runs. The source-to-ELF association relies on the recorder.
No claim is made about general
ELF support, execution permissions after startup, or the Rust and JS
implementations obeying the model on all inputs.

The mapped file must fit in initial memory, while the last zero-fill
tail can extend beyond it. For a successful cold allocation, `room`
bounds all load regions below the page-aligned stack and `growth`
proves that file bytes and zero-fill remain correct in the bounded
memory after growth. The test grows the actual memory before inspecting
the complete zero-fill ranges. The checker compares the observed byte
length to the model's page rounding, stack allowance and argv space.
This assumes successful memory growth. Saved checkpoint restoration and
subsequent writes to the stack, argv and guest memory are separate.

## Cold startup arguments

[Arguments.lean](Arguments.lean) models the initial frame created by
`host.mjs`. Each argument is a list of UTF-8 bytes without its terminator.
The stack starts 64 MiB beyond the page-rounded load extent. The first
word is the argument count. Nonzero absolute pointers, a null pointer,
an empty environment, the pair AT_PAGESZ and 4096, and a terminating
zero pair precede the strings. Wasm allocation pages are 65,536 bytes.

* `placed` proves alignment and separation from every load, assuming a
  frame that fits the 1 MiB reservation and a successful memory32 request.
* `argument` relates every table slot to its exact string suffix and the
  first NUL for arbitrary NUL-free arguments, including empty strings.
* `startup` decodes the count and scans the actual modeled little-endian
  slots. For a nonempty vector, the scan ends at the environment and
  finds the final argument's address as its maximum. The final NUL ends
  exactly at the frame boundary. `aux` checks the environment and
  auxiliary words. The public API supplies a program name even when
  there are no additional arguments.

Run the following in the offline archive.

```sh
node formal/arguments.mjs > argv.log
python3 formal/arguments.py argv.log --lean lean
```

A guest writes its 1 MiB argument reservation to stdout before changing
its stack. The recorder compares the raw ELF loader and packaged program
with acceleration enabled and disabled, plus the bundled public API.
It checks rejection of embedded NULs and exercises empty and multibyte
arguments, growth, the largest accepted size and one byte over it. Lean
replays six captured frames and distinguishes 36 changed bytes.

This matches the pointer and NUL scan conventions in the native startup
proofs. The Wasm host bypasses the native adapter and uses a fixed empty
environment. The proof assumes encoded byte strings, fresh zero-filled
memory and the modeled frame. It does not extract the JavaScript writer,
verify Unicode conversion, cover checkpoint restoration, or compose
the Lean argument model with native AnTT machine execution.

## From a stored MIR definition to a linked function

[BodySymbol.lean](BodySymbol.lean) decodes the ID, compact name, optional
signature and source packet at a supplied definition boundary. `identity`
recovers the exact prefix and the corresponding object definition with
the same ID and name. `captured` ties the selected slices to both stage
outputs under replay when the boundaries are supplied.

[BodyFile.lean](BodyFile.lean) derives the application body boundary
from the full sequential file. It checks the stage banner, versions,
definition count, signatures, source packets, summaries and remaining
lists through the two zero directory lengths. Only rows in the first
list are eligible. Selection requires exactly one match on either ID or
name, and that row must match both. The proof reconstructs the bytes
on either side of the row and derives a bounded slice. `BodyFile.product`
then applies the loaded call theorem without a supplied body offset.

The ELF report includes the complete wordmath bodies file. Lean checks
the selected row against the JavaScript observation and checks the
linked call starting from the full file. Additional examples cover
a decoy inside a signature, linked-only definitions, duplicates and
trailing bytes. These structural examples leave checksums to the host.
The archive includes `test-stages.mjs` for a two-module replay using
`RATTLE_DIST=. node --test test-stages.mjs`.

For a non-generic binary u64 call with the baseline scratch layout,
`binary` encodes a direct call on copies of locals 0 and 1 and a return
of local 2. `targetUnique` proves uniqueness of the 64-bit callee ID.
`linked` connects the ID to the caller's Near relocation, helper definition,
linked branch and multiply word. `product` combines the captured MIR
evaluation with the existing loaded ARM64 call proof for all u64 inputs,
assuming the referenced helper implements wrapping multiplication.

The wordmath fixture matches four retained functions by both name and
ID and rejects a changed ID with a recomputed checksum. The ELF command
below checks the original product record and eight mutations covering the
ID, name, signature and source tags, packet length, target, argument and
return. At this layer the library object, helper boundary, body checksums, helper contract and
transcription of the packed format remain trusted inputs. No general
MIR interpreter, optimization proof or derivation from source is implied.

## Near calls

The wordmath caller invokes a library function. Eight definitions in
this kit's core object share the multiply and return sequence, including
signed and unsigned variants. [objects.mjs](objects.mjs) locates a
unique matching function record for each of the two exact names, checks
the code lengths and Near relocation lists and compares the caller's
target ID to the declared ID of the unsigned u64 wrapping helper.
It compares both complete symbol bodies to the recorded code after
applying the two stack-probe patches and the call patch. Run the ELF
readback commands above to check the call witness as well.

[Relocation.lean](Relocation.lean) checks the six words before and after
direct-call relaxation, including the return push and the retained signed
literal. For any accepted aligned in-range target, `checked` proves
agreement between the target ID fields, the destination computed from
the PC-relative literal and the branch destination accepted by the JIT.
The PC supplied to the checker is the ADR address. The direct B sits
eight bytes later and the return address is 24 bytes after the ADR.

[The object reader](../object.mjs) walks the sequential index, verifies
each block checksum and parses each declaration at its record boundary.
It reconstructs the lazy lookup pages, bucket starts, per-item rows,
declaration checksums and import copies. A name embedded in a recipe,
interface or machine code cannot supply a function. The reader checks
marked block references and the framing of waiting lists. It leaves
the choice of those lists and general symbol resolution to the linker.
Run `node --test test-object.mjs` for decoys, truncations and internally
checksummed but inconsistent directories.

[ObjectFile.lean](ObjectFile.lean) takes a decoded table of lengths and
checksums and a checksum function. Every accepted sequence covers exactly
the supplied bytes. Summing the preceding lengths gives the position of
each block. At a supplied declaration boundary, a successful function
parse reconstructs the exact bytes through the code and leaves the
relocation suffix unchanged. The linked report contains both original
records. Lean decodes their names, checks the code slices and relocation
lists, and ties the referenced ID to the helper and the direct branch.
The readback tests the actual load bias and rejects a flipped bit in
the target ID. Given a matching cold build, accepted ELF and package,
executable ranges, the checked call and a linked multiply at offset 80,
`loadedCall` proves that the same initialized memory supplies the branch
to the helper and the multiply. The modeled interpreter and Wasm register
step agree at that multiply assuming matching input registers.

For the fixed wordmath path, `operands` runs the first 33 modeled ARM64
instructions through the call and prologue. For all input words it proves
the two multiply operands, PC and saved return address. `mixed` runs
the ten Wasm bytes in place of instruction 34, restores X0, advances the
PC and runs the remaining ARM64 steps. With an executable return address
and an observed cell outside the scratch area, it proves the wrapped
product, return PC, stack adjustment, frame pointer and preservation of
that cell. Fuel and the incoming Wasm operand stack are unchanged across
this fragment. This assumes the fixed path and a spill of the entry
registers. The surrounding JIT dispatch and fuel charge remain separate.

[ObjectIndex.lean](ObjectIndex.lean) reads the complete application object.
It counts back from the listing footer and index length, skips imports,
pairs sizes with checksums and checks the version, depth, index and block
checksums using a four-lane model. The proof reconstructs the sequence
of blocks and each group's definitions. The reader skips initialized
runs, pointers and variable-width relocations by their encoded sizes.
It selects exactly one function of the requested name. The resulting
slice is bounded by the original file. The wordmath check uses the same
compiler identifier and caller bytes as the bodies proof. The optional
`--object-out` report requires the corresponding `--object` file.
Without those flags the ELF command checks the supplied caller alone.

`ObjectIndex.product` derives both application slices under replay.
The JavaScript reader still checks the listing directory, import copies,
footer checksums and group declaration consistency. The formal reader
does not validate those properties or derive the library helper slice.
The mapping of checksums to the compiler implementation remains an
assumption. The proof assumes that the ELF reader has
located the right symbols. Stack-probe linkage, scratch-register liveness
and return-stack safety for arbitrary calls remain open.


## Library helper execution

[Helper.lean](Helper.lean) reads the two unsigned wrapping helpers from
the records reported by the wordmath test. It checks the ID, name, code
extent and probe relocation, then fetches every instruction on the fast
path from the code bytes. `exactPath` bounds each fetch and `fromElf`
binds the same words to the executable ELF segments under the existing
path checks. The report checks both records and 16 changes to the IDs,
names, instructions or relocations.

`frame` allows an arbitrary register bank, initial stack pointer and
memory in the word-addressed model. With a passing signed stack guard
and an executable saved return address, the helper returns a wrapping
difference or product. Only X0, X4, X16 and X17 can change. Stores are
confined to offsets −8, −32, −40 and −48 from the incoming stack pointer.
`fastOnly` proves both conditions necessary and sufficient for the
23-instruction path. On guard failure `probeExit` stops after eight
instructions at the first probe instruction.

`replay` discharges the multiplication assumption in `ObjectIndex.product`
by executing the selected helper. For every choice of fallback the call
succeeds with the same value. The packed call, loaded interpreter path
and mixed execution containing the Wasm multiply fragment agree on the
result. The fragment preserves its incoming operand stack and fuel.
This does not prove the entire trace emitter. The helper record boundary,
interface semantics, library identity, stack-probe implementation and
translation from the cell model to byte-addressed memory remain outside
the theorem.

The existing wordmath command also runs each helper directly on 320
input pairs with varying aligned stacks, register contents and guard
values. It compares the interpreter and JIT register and stack images,
checks indirect-return retry and tests a guard one byte above the frame
bottom. The test stops at the probe entry before invoking the slow path.
