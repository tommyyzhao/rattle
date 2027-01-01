# Rattle programs under WebAssembly

The [proof coverage and remaining assumptions](formal/README.md#compiler-loader-loop-and-host-composition)
describe which compiler, interpreter, JIT and host operations have checked
models. The general compiler still links with `--unproved`.

For import-free two-word libraries, see the [direct Wasm compiler](direct/README.md).
Its optional AnTT check covers canonical source declarations, all-input
body semantics and module bytes in a restricted model. Include Model.antt
from `python3 direct/pack.py .build/dist/Model.antt` before archiving
a proof-enabled kit to ship this check.

If using the offline ZIP, extract it locally first. Use **Upload Files**
in Vibe Work to attach the six JavaScript modules
`rattle.mjs` and `data0.mjs` through `data4.mjs`. Ask Work to use the
original attachments in its Linux sandbox, keep them together and run
these commands. Use a foreground shell with enough time for the first build. Node is
the only runtime dependency. The CLI and the runtime are versioned
together, so keep the six files from one build together. The optional
proof checker needs six additional data files. See [AnTT](#antt-checks)
for the full ten-attachment upload and acceptance test.

```sh
node rattle.mjs doctor
node rattle.mjs example > sample.rt
node rattle.mjs compile sample.rt sample.wasm
node rattle.mjs run sample.wasm 10
```

The result is `sum(10) = 88`. Use `node rattle.mjs self-test` to exercise
the six uploads in one command. It compiles a sample, checks twelve results
against a BigInt calculation, requires a type error in a separate module,
builds the corrected project, checks its output and confirms byte-identical
output after reverting the edit. It prints a JSON receipt on success.
Allow several minutes on slow machines.

Change the source and compile again. For a
multi-file crate, name the program root first and list its other source
files after the output path. They must be under the root file's directory.
The compiler reads only the supplied files and its own kit. The run step
needs just the CLI and the application Wasm. If Vibe resets its working
directory, ask it to copy the six original uploads into a new directory.
Save any source and generated programs you want to keep separately.
Run `python3 check.py .` in the extracted directory for a smoke test
including a two-file example and a compiler error.

## Editing and running programs

Use `node rattle.mjs --help` for the command list. The following commands
work with a directory containing `main.rt` and optional submodules.

```sh
node rattle.mjs check project
node rattle.mjs run project 10
node rattle.mjs compile project app.wasm
printf 'input\n' | node rattle.mjs run --stdin app.wasm 10
```

A directory includes regular .rt files recursively, skipping hidden entries,
symlinks and node_modules. For a single file with dependencies, use
`node rattle.mjs compile calc.rt calc.wasm math.rt`. The check command
generates an object in memory and skips linking. A failed build keeps
the previous output intact. Always check the command's exit status.
The run command forwards the program's exit status, stdout and stderr.
By default it supplies empty input and buffers both output streams.
Use `--stdin` for a pipe or interactive terminal. Reads then block on demand
and each guest write goes directly to stdout or stderr. A program can
reply to a line before its caller closes stdin. The guest's library may
still buffer its own writes. The output limit applies in both modes. A guest
panic reports the source location and exits with status 132, the shell
status for the illegal instruction used by this runtime. The worker
remains available for the next request.

### Node and TypeScript

Import the same ES module in a script to keep the compiler loaded across
edits. For an interactive tool use a worker to keep the event loop available.

```js
import {createWorker} from './rattle.mjs';

const worker = createWorker();
try {
  const files = {'main.rt': 'fn main() { println!("hello"); }'};
  const {wasm, timings} = await worker.compile('main.rt', files);
  const result = await worker.run(wasm, {args: [], timeout: 10000});
  console.log(timings, result.code, result.stdout.toString());
} finally {
  await worker.close();
}
```

See [example.mts](example.mts) and [rattle.d.mts](rattle.d.mts) for a
typed example. Run `node example.mts` on a Node version with TypeScript
stripping enabled. Node strips the annotations without checking them.
Use a TypeScript checker separately for static checks on the harness.
Run `node --test test-collatz.mts` in the extracted ZIP to exercise a
two-module project across a series of edits. Each worker accepts one
request at a time. Both methods
take an optional AbortSignal in `signal` and a timeout in milliseconds
(default 300000). Cancelling or timing out terminates the worker. The next
request creates a fresh one. Call `close()` when done.

The synchronous API is `const build = createCompiler()` followed by
`build(root, sources)` and `runProgram(wasm, options)`. Source keys are
relative POSIX paths. Values are strings or bytes. A failed compilation
throws `CompileError` with stage, code, stderr and diagnostics. Diagnostics
include the first source location for each matching error heading. Retain
stderr for notes and errors without a span. Use `{check:true}` to omit
the link. Output streams in the JS API are byte buffers.

### Long-lived process

`node rattle.mjs serve` reads newline-delimited JSON on stdin and emits
one JSON response per request on stdout. For example, feed it these lines.

```jsonl
{"id":1,"op":"check","sources":{"main.rt":"fn main() { let x: u64 = true; }"}}
{"id":2,"op":"run","sources":{"main.rt":"fn main() { println!(\"hello\"); }"}}
```

Use `root` to override main.rt, `args` for arguments and `stdin` for
UTF-8 input. The `compile` operation returns base64 Wasm. A successful
run carries the program's numeric code and UTF-8 stdout and stderr.
`ok` indicates completion of the request, so inspect the code as well.
Errors have `ok:false` and a message. A bad request does not end the stream.

### Replaying a complete build

From a Node ES module with the kit alongside it, use the synchronous
API for a cold capture and a separate cold replay.

```js
import {buildStages, replayStages, runProgram} from './rattle.mjs';
const files = {
  'main.rt': 'mod math; fn main() { println!("{}", math::answer()); }',
  'math.rt': 'pub fn answer() -> u64 { 42 }',
};
const record = buildStages('main.rt', files);
const bytes = replayStages('main.rt', files, record);
console.log(runProgram(bytes).stdout.toString());
```

The record includes the root, a private copy of all source bytes,
`bodies` (the compiler's binary .rtb), `object`, the full linked `elf` and
`wasm`. Keep these private if the sources are private. Replay compares all
six fields including relative module names and ELF metadata outside memory.
It returns the fresh package. Timings and diagnostic text are informational.
The extra passes cost time and memory. Ordinary builds skip the bodies pass.
Each fresh application object passes through [the object reader](object.mjs)
before linking. It checks block and directory consistency. Stage capture
also checks the seven library objects and compares depth limits. See
[the proof scope](formal/README.md#near-calls) for what this covers.

The bundled ARM64 frontend supports `bodies` and rejects the separate
`mir` command. Both `bodies` and `object` read the source with the same
interfaces and check flags. Capture checks the compiler, interface and
dependency versions on those two independent outputs. Object generation
does not consume the captured file. Replay establishes byte agreement
for this build. Capture now checks the sequential full-crate bodies
format, including record lengths, tags, checksums and the empty directory
footer. Packed MIR is opaque to this check. The separate
[body and symbol proof](formal/README.md#from-a-stored-mir-definition-to-a-linked-function)
covers a direct binary call, with general source and MIR semantics open.

### What is reused

After reading the library, the object step can save the guest registers
and nonzero memory pages immediately before its first source lookup.
A later build with the same compiler arguments repeats that lookup with a
fresh in-memory filesystem, including any additions or deletions. The
link step always starts from scratch on edits. One successful application
is cached by root, execution mode, ordered paths and exact source bytes.
The in-memory entry retains one private copy of the inputs, up to the
32 MiB source limit, in addition to the compiled application. The caller
receives its own copy. The API keeps these caches in memory. Use
`createCompiler({warm:false})` to disable both caches. Timings are in
milliseconds. A `restored` build reused the library state, and a `cached`
build reused an identical application.

For the CLI, set `RATTLE_CACHE` to a trusted private directory to reuse a
successful build across Node processes. For example, use
`RATTLE_CACHE=.cache node rattle.mjs run project 10`. The cache stores
one entry per root. The key includes the CLI bytes with the kit manifest,
root and source digests. Corruption or a changed input triggers a fresh
build. An error cannot replace the last successful entry. The CLI always
loads and checks the kit first. Both `check` and `RATTLE_SLOW=1` bypass
the disk cache. Set `RATTLE_TRACE=1` to see hits.

## How it runs

The port uses the existing Rattle compiler, baseline generator, linker and
seven library objects from the [Linux ARM64 kit](../linux-arm64/NATIVE.md).
The Node host passes source files through an in-memory filesystem. Each
compiler process runs in the ARM64 interpreter compiled to Wasm from [vm.rs](vm.rs),
using the virtual syscall convention from [entry.S](../linux-arm64/entry.S).
The compiler type-checks and lowers the crate and links an ARM64 Linux PIE.
The packager makes a Wasm module by combining the interpreter with the
linked program in an active data segment. The host starts a fresh instance,
constructs argv and implements the two imports `env.syscall` and `env.fault`.
Neither compilation nor execution launches a native executable.
The packager checks the runtime prefix, active segment and mapped file
bytes on each build. At execution the API, worker and CLI read the package
again and require the exact bundled VM, canonical active segment and
matching ELF extent. The loader expects little-endian ELF64 headers,
ordered nonoverlapping loads at their file offsets, zero padding between
file ranges and an executable entry stub and destination. See the
[segment proof](formal/README.md#linked-segments-and-register-execution).
Recompile applications from other VM versions.
Adding custom Wasm sections after packaging will also be rejected.
A different guest image of the same shape can still run. Use a trusted
source record and `replayStages` to compare its contents. See the [memory initialization theorem](formal/README.md#cli-packaging).

ARM64 instructions remain in the program. A hot application loop may
run as a second core Wasm module sharing the interpreter's linear memory.
The native backend's proofs do not extend to either execution path. The
command uses the native kit's unproved link and the same checks and cast
options as its shell driver. Bootstrapping the compiler from source is
outside this kit. The direct Wasm emitter for eight leaves below is a
separate experiment.

The VM implements integer and memory instructions used by these builds
and a subset of Linux calls. It includes the
baseline assembler's scalar f32 and f64 operations, comparisons,
conversions, rounding and fused multiply-add. Full ARM64 emulation and
NaN payload preservation across engines are outside this implementation.
Use trusted inputs, including the Wasm passed to run. In-process execution
does not isolate arbitrary Wasm. The synchronous API has no wall timeout.
Mappings are reclaimed when an instance ends. There is a 64 MiB guest
stack, a 100 billion instruction limit per invocation, a 124 MiB limit on
embedded program segments and a Wasm32 address space. Default guest
memory growth is capped at 1 GiB. Combined output is capped at 16 MiB.
The source map is limited to 4096 files and 32 MiB. These limits do not
bound total Node process memory, which also holds the kit, buffers and
cached pages. Only the baseline
path is supported. Unsupported instructions or operations can trap.

## Guest threads, files and TCP

Recompile old applications to include the scheduler. A single host thread
runs Rattle's guest threads in round-robin order. They share linear memory
and descriptors. The host saves the integer, floating-point and vector
registers, flags and PC on each handoff. It implements the runtime's clone
flags, thread IDs, yield, futex wait/wake, thread exit and process exit.
With multiple live threads a slice is at most 65,536 decoded instructions.
All threads consume one instruction budget. There are at most 64 live
threads and the memory cap can bind sooner. Deadlock is reported when all
threads wait indefinitely. A single idle futex sleep is limited to 30 s.
Blocking host I/O pauses all guests. The scheduler provides concurrency on
one core. It does not simulate weak-memory interleavings.
The host rejects inconsistent event codes, trace lengths and fuel returns.
See the [scheduler model and tests](formal/README.md#scheduling-and-exclusive-access)
for the exact assumptions about queues, fuel and exclusive access.

```sh
node rattle.mjs run threads.rt
node rattle.mjs run mutex.rt
mkdir scratch
node rattle.mjs compile io.rt io.wasm
node rattle.mjs run --dir scratch io.wasm write
node rattle.mjs run --dir scratch io.wasm read
node --test test-runtime.mjs
```

The two invocations use the same host directory. The first writes and
renames a file. The second prints `hello` and removes the file. Use a
dedicated, stable directory which other processes cannot replace or change
concurrently. The guest can read, create, overwrite, rename and remove
regular files immediately under `/work`. The first filename character must
be ASCII alphanumeric or underscore. The remaining characters may also
include dots, hyphens and spaces, up to 200 characters total. Links and
nested paths are rejected. The write budget is 64 MiB per execution and
at most 32 host files and streams can be open. Data survives closing the
process on the same host filesystem. A cloud workspace reset may erase it.

For a TCP peer on the local machine use
`node rattle.mjs run --tcp echo=127.0.0.1:8000 io.wasm echo`. The peer must
read five bytes and reply with five. The test starts its own loopback peer
and splits the reply. Each named stream is opened with a read/write
`File` at `/net/NAME`. The host connects to that configured numeric address
and port, with a five-second timeout per operation. Use `read` in a loop
to handle partial replies. The pinned linker rejects direct socket calls
and some library methods that pull in `lseek`, including `read_exact` on
this file. Listening, UDP and arbitrary DNS are unavailable.

The same opt-ins are available to `runProgram` and `worker.run` as
`{dir, tcp:{echo:{host:'127.0.0.1',port:8000}}}`. Host grants default to
none. They are never passed to the guest compiler or selected by a JSON
server request. The bundled interpreter still requires trusted code.

## AnTT checks

```sh
node rattle.mjs prove sum.antt
pin=$(node rattle.mjs compile --proof sum.antt sample.rt sample.wasm)
node rattle.mjs replay "$pin" sum.antt sample.rt sample.wasm
node --test --test-concurrency=1 test-proof.mjs test-replay.mjs
```

The optional `checkProof(source,{timeout:180000})` API resolves to
`{code,messages}`. The timeout is in milliseconds. Success requires exit
status zero and a complete checker summary with at least one declaration,
zero rejections and zero holes. Missing inputs, traps, termination and
timeout cannot produce a successful receipt. The CLI checks the module
before compiling. The check applies to the supplied
AnTT module, independently of the Rattle source. The example proves
20 + 22 = 42. It provides no certificate for the executable.

A successful gated compile prints the SHA-256 of `sample.wasm.proof.json`
on stdout. Save that digest independently in a trusted build record. The
receipt identifies all source modules by relative path and content hash,
the root, the standalone proof and declaration count, checker version and
asset hashes, bundled CLI, compiler kit and Wasm output. Its coverage is
`standalone-antt` and `executableProved` is false. A digest taken from a
replacement receipt cannot establish the original inputs.

Use the same source arguments and a separately retained digest for
`replay`. It checks the receipt and inputs, reruns AnTT, rebuilds from
source and compares the full Wasm bytes without publishing anything.
Both commands bypass the build cache. Always check the exit status and
retain a pin only after success. The Wasm and receipt are each published
by rename in that order. Interruption between renames can leave a
mismatched pair, which replay rejects. Use a stable private build folder.

The checker is the project's published Wasm build `5cb23fd4f93b`, using
Node's experimental WASI preview 1. Each check gets a fresh Node child
process, temporary directory, the project's standard library and its
trusted precomputed import cache. The checker child uses V8's baseline
Wasm compiler with lazy compilation and one compilation task. The OS
reclaims the checker memory after every verdict. On Workpool x86-64
Node 26.15.1, checking sum.antt with the same pinned inputs took 827,352
KiB peak RSS with the default engine and 704,340 KiB with those flags
(`rattle-w4-measure`). Both runs admitted one declaration with 149 imported
kernel items on trust. Larger proofs and errors can require more memory.
WASI imports are wrapped in plain JS
trampolines to avoid a Node 22 (V8 12.4) Fast-API GC crash in `uvwasi`.
Supply one module up to 1 MiB in the bundled Try project. The main kernel
runs with native natural numbers enabled. The proved kernel is absent.
See the [AnTT Wasm notes](../../antt/tools/wasm/README.md). Use Node
22.22.3 or newer with the checker flags available. Allow headroom for
the harness and any other processes in the same memory cgroup.

For small proofs in a memory-constrained sandbox, set
`RATTLE_ANTT_PROFILE=compact` before running the compiler and replay.
This profile sets `--arena-nodes 262144 --no-cache`. It rechecks imported
source and reduces the space available for term nodes. It can cost more
time and memory for valid proofs. A large library can exhaust the smaller
arena. No automatic retry or change of profile occurs. The receipt pins
the checker flags, so replay with a different profile fails. The default
profile uses the published import cache.

On x64 Workpool, the nested proof tests passed with a 985 MiB limit in
compact mode (`rattle-w4-compact1`, peak 1,014,546,432 bytes). The same
tests under the default profile were interrupted at 945 and 1,030 MiB.
A separate run with more headroom passed. The hole was the largest case.
These numbers describe this fixture and host only.

From the repository, after assembling the CLI,
fetch the two pinned compressed artifacts and split them into data files
with `python3 proof-kit.py .build/dist`. For offline packing, first place
`antt.wasm.gz` and `std.bin.gz` in that directory. Both packaging and
loading check the SHA-256 digests before decompression.

To prepare a single combined Vibe run, use
`python3 cloud.py .build/dist .build/cloud`. Upload the ten original
`cloud0.mjs` through `cloud9.mjs` files. In a fresh directory run
`node cloud0.mjs`, then `cd rattle-check` and run
`node --test --test-concurrency=1 test-runtime.mjs test-proof.mjs test-replay.mjs`.
The unpacker writes a new directory and checks the data before use.
No package installation is needed.

## ARM64 loop performance

The decoder records one turn of a frequently taken short back edge.
It compiles supported integer operations, flags, memory accesses, calls
and conditional branches to Wasm. A changed branch target, memory
guard or insufficient fuel returns control to the decoder. Unsupported
paths stay interpreted. Traces are local to one execution. Set
`fast:false` on the run API or `RATTLE_SLOW=1` to disable them.
Compiler object generation and linking still use the ordinary decoder.

Before instantiation, an independent reader checks the complete emitted
module against guest memory. A mismatched byte stops compilation with
`invalid trace module`. See the [layout proof and its limits](formal/README.md#whole-trace-module-layout).
The [register loop proof](formal/README.md#register-loops-from-guest-file-to-trace-return)
also checks repeated turns against guest file bytes. The
[mixed trace proof](formal/README.md#mixed-arithmetic-and-conditional-exits)
covers internal conditional exits and their scheduler charges, including
[branches on fresh flags](formal/README.md#flag-writes-inside-mixed-traces)
after ADDS, SUBS or ANDS. When resuming a
compiler checkpoint or scheduled guest, the interpreter clears the
reserved X31 slot to match the zero operand used by traces.

```sh
node benchmark.mjs
node benchmark.mjs bench.wasm previous-bench.wasm
```

The first command compiles bench.rt once. The second accepts two builds
of the same computation for a version comparison. Each timed run uses a
fresh instance. Three seeds alternate the order of the two engines. The
reference computes the affine recurrence by repeated squaring. Set
`ROUNDS` and `SAMPLES` to vary the workload. On Workpool Axon, Node
24.24.0 ARM64, job `rattle-w3-bench2` timed the same linked image with
the previous interpreter at 26,246, 13,254 and 26,698 ms and with loop
compilation at 1,075, 1,014 and 974 ms. The median speedup was 25.88×
for three million iterations of this integer loop. This measurement
includes startup and does not predict build times or other programs.
The initial design ran the entire trace in one invocation and measured
6.07× on a different phone. Returning periodically lets V8 enter optimized
code during the first long loop. Inside Vibe Work's Linux x64 cloud
sandbox (Node 22.23.5, V8 12.4), the same three-million-iteration
benchmark measured 8.76×–10.61× across repeated runs (2,268–3,029 ms
interpreted vs 259–293 ms with loop compilation).

## Build the offline package

From this directory, with Rust's `wasm32-unknown-unknown` target installed
and a matching unpacked [kit](../linux-arm64/NATIVE.md), choose a new output
directory. Keep the kit's LICENSE, NOTICE and notices tree when distributing
the modules.

```sh
sh build.sh
node --test test-vm.mjs test-loops.mjs test-scheduler.mjs test-memory.mjs
node resources.mjs /path/to/rattle-linux .build/dist
python3 package.py .build/dist
RATTLE_DIST=.build/dist node --test --test-concurrency=1 test-verdict.mjs test-signed.mjs test-loader.mjs test-stages.mjs
python3 check.py .build/dist
```

The kit manifest records each module digest and a digest of the uncompressed
compiler and library. The loader reads the data modules without executing
them. The checks detect mismatched files. They do not authenticate the
publisher. Distribute trusted copies of the CLI and the ZIP.

```sh
node .build/dist/rattle.mjs compile sample.rt .build/dist/sample.wasm
node --test --test-concurrency=1 test-session.mjs test-worker.mjs test-cache.mjs test-edits.mjs
node .build/dist/example.mts
cp test-collatz.mts .build/dist/
node --test .build/dist/test-collatz.mts
python3 check-examples.py .build/dist
python3 archive.py .build/dist /path/to/rattle-linux .build/offline.zip
```

The repository-only `check-examples.py` compiles the term evaluator,
budget ledger, rate guard and handle ledger with the supplied CLI.
It uses the reference checks in the parent directory. To select workloads,
append names such as `term handles` or `budget rate`. The full term,
budget and rate inputs exceeded the native checks' 60-second deadline
in one process on Workpool. The Wasm check therefore groups up to 10,000
independent terms or rate rows, or 1,000 complete budget histories, per
process. It preserves the deadlines, record boundaries, expected bytes
and the separate live pipe tests. Allow several minutes per workload.

In an extracted ZIP, set `RATTLE_DIST=.` when running the Node tests
and first compile sample.rt to sample.wasm. Use `sha256sum -c SHA256SUMS`
to check the extracted files. To compare floating-point output on ARM64
Linux with an unpacked application kit, use these commands.

```sh
node rattle.mjs compile floats.rt floats.wasm
bash /path/to/rattle-linux/compile-native.sh floats.rt native
node test-floats.mjs rattle.mjs floats.wasm ./native
```

The basic compiler needs six .mjs files. The generator compresses the
compiler and library into five data modules. The CLI includes the guest
runtime and the sample source. An unpacked kit can also be used directly.

```sh
node compile.mjs /path/to/rattle-linux sample.rt .build/sample.wasm
node run.mjs .build/sample.wasm 10
```

Set `RATTLE_TRACE=1` for file opens and timings, or `all` for syscalls.
For compiler SHA-256
`4cff7b64967d42f2909d4cfd1027b9b4b662aa6d2a5dd3328a360c39ef4cdb4d`,
the runtime implements the compiler's file checksum directly in Wasm at
its known entry point. Files still have to match their checksums. Set
`RATTLE_SLOW=1` to interpret that routine as well. Other compiler builds
always use their own routine. Workpool runs 12 and 13 of `rattle-vm-1035`
produced identical sample modules with both settings.

## Direct Wasm pilot for u64 leaves

The pilot compares emitted bytes against the image in the Lean theorem
before instantiation. See [checking emitted Wasm](formal/README.md)
for the eight export proofs, AnTT checks and remaining assumptions.

Run `node port-macos/wasm/pilot.js` or supply that single generated script as
one Vibe input. No packages, file reads, WASI or network. The first JSON line
reports runtime capabilities and source SHA-256 digests. Require the second
line with 8,992 checks and a caught valid mutation, and a successful exit.
The host must support modern JS (including BigInt literals), synchronous
Wasm compilation and i64/BigInt calls. Vibe Work also ran this check on Node 22.23.5.

Regenerate from the repository root with the integrated native extractor.

```sh
d=$(mktemp -d)
python3 port-macos/wasm/bundle.py > "$d/pilot.js"
cmp "$d/pilot.js" port-macos/wasm/pilot.js && node "$d/pilot.js"
```

The native validator extracts the pure prefix of each source. Only the eight named
two-u64 leaves have independent contract formulas. The extractor accepts
a or b, up to 16 wrapping add/sub/mul steps with a or b, or unsigned
less-than selecting between arguments. The script lowers these terms to
one core Wasm module. It ignores main, I/O and proof text. No other types,
arbitrary calls, checked arithmetic, loops, memory or general Rattle parsing.

Workpool rattle-wasm-1035b7-v1 on moto exited 0 on Node 24.24.0,
V8 13.6.233.17-node.66. All eight exports passed 100 boundary pairs and
1,024 xorshift64 pairs each (seed 90440541162565). The 207-byte module
had zero imports. Changing add to sub still validated and instantiated,
then returned 18446744073709551615 for (0,1) instead of 1.
These are sampled checks only. No Wasm proof, AnTT run or self-hosting.

## Compiler session checks, 2026-12-30

On Pixel, Workpool job `rattle-wasm-prod-warm1` compiled the sample in
93.7 seconds, rejected an invalid edit, built a different application
and rebuilt the original in 30.0 seconds. Both sample modules were
byte-identical. On Axon, `rattle-wasm-prod-session1` passed the four
session tests, including module deletion, diagnostics, Unicode I/O,
a nonzero program exit and an interrupted sequence of valid and invalid
requests. On Pixel, `rattle-wasm-prod-worker2` passed strict TypeScript
5.9.3 checking, worker cancellation and restart tests, and the typed
two-file example. These timings describe one run of the session
implementation before adding floating-point support.

The updated VM passed the scalar instruction and trap checks in
`rattle-wasm-prod-unit1`. The same compiler built [floats.rt](floats.rt)
for both runtimes. All 74 cases matched native ARM64 byte for byte in
`rattle-wasm-prod-float-native1`, including two cancellation cases with
independent known answers. In `rattle-wasm-prod-cache1` the unchanged CLI
run took 1.15 seconds on Pixel after an 86.7 second cold run. A truncated
cache entry caused a rebuild, a change to a module affected the output,
and an invalid edit produced a diagnostic. `rattle-wasm-prod-self1` checked
13 runs and one type error on Pixel. The sample compiled as main.rt had
SHA-256 `77b6a13271ea7c865583dd70e23794133c727f96f088099f772882c00d3707d0`.
The panic reporting correction was tested with missing and malformed
arguments followed by a valid invocation in `rattle-wasm-prod-error3`.

## Vibe Work development session, 2026-12-30

On x64 Linux with Node 22.23.5 and V8 12.4.254.21-node.57, Vibe Work
copied six unmodified attachments into a clean directory. It ran the CLI
with SHA-256 `06c6efa22534155f25a1c01786d164d6cebebc77466e739f458506652cd6a904`
before the interactive pipe change. Both `doctor` and `self-test` exited 0.
The latter took 46.0 seconds internally. It reported 13 runs, one required
type diagnostic, a cache hit and the same sample digest as Workpool above.

Vibe wrote two Rattle modules to count Collatz steps and a TypeScript
driver using `createWorker`. It checked 16 positive boundary cases and
12 seeded values against a BigInt reference, then compared the reference
to Python. All 28 results agreed on each of three builds. The first build
took 28.0 seconds. Switching the helper to wrapping addition took 8.6
seconds. Assigning a Boolean to a u64 produced an object-stage error at
math.rt line 2, column 26. Restoring the initial program took 8.5 seconds
and produced identical bytes. Repeating the same request took 1 ms.
These are individual observations on that sandbox.

[test-collatz.mts](test-collatz.mts) replays those sources, edits and
inputs with a separate BigInt calculation. Workpool job
`rattle-wasm-prod-collatz1` on ARM64 passed all 84 comparisons, the
required diagnostic, the identical rebuild and the cache check. Its
two module lengths and the reported hash prefixes and suffixes matched
Vibe's report. Zero is excluded because the example loops forever on it.
The test checks for overflow along each sampled trajectory.

Vibe could execute typed .mts files and run `node --test`, which caught
an intentionally false assertion. Neither tsc nor tsx was installed.
Node accepted an intentionally mistyped assignment. The Rattle object
step performed its own type checks inside the sandbox.

## Initial Vibe end-to-end check, 2026-12-30

The following hashes and times are for the original six modules.
The new interpreter changes the resulting Wasm bytes.

The tested application kit was `rattle-linux-optimized.tar.xz` with SHA-256
`89443f94925cbdbdda736d972cecbb330f8c869fd576e9a155fb3a1fbc4ff86a`.
The guest interpreter was built with rustc 1.94.0. The six offline modules
totaled 22,448,018 bytes. Node 22.23.5 on Vibe Work's x86-64 Linux sandbox
compiled `sample.rt` twice. The foreground build took 23 seconds. A background
command with inherited streams had been killed when the shell returned.

The resulting 612,912-byte Wasm file had SHA-256
`ad4b9e9571177ceaf5a792460be78830545eda9f7239a100a68e759c72cf180a`,
also produced on ARM64 Linux by Workpool under Node 24.24.0. Vibe ran
the module in five fresh Node processes. All five outputs agreed with
an independent Python calculation.

```text
sum(0) = 0
sum(1) = 0
sum(10) = 88
sum(50) = 20365011073
sum(100) = 1298777728820984004
```

Workpool job `rattle-vm-1035-15` on Axon also compared all five outputs
byte for byte with a native ARM64 build of the same source. It exited 0.

In a fresh Vibe workspace, the original six uploads were restored. The
two sources in [check.py](check.py) compiled with the following command
in 23 seconds, with the checksum optimization disabled.

```sh
RATTLE_SLOW=1 node rattle.mjs compile calc.rt calc.wasm math.rt
node rattle.mjs run calc.wasm 48 18
```

The 629,296-byte module had SHA-256
`210dcaeef1a8009e38e387ffc3fc400a3885e6cedc77565c43fa43105c18de79`,
also produced by Workpool job `rattle-vm-1035-16` on Moto. Four runs
matched Python's `math.gcd`, including zero and the largest u64. A source
assigning `true` to a u64 produced the expected type diagnostic, exited 1
and created no Wasm file.

## Signed integer loads

The ARM64 interpreter and loop compiler support immediate LDRSB and LDRSH
to W or X and LDRSW to X, including unscaled and indexed addressing.
The loop compiler transfers control to the interpreter before an out-of-range
access or a store overlapping the recorded code interval. See the
[memory proofs and their limits](formal/README.md#integer-memory-access).
Rebuild the CLI and regenerate packaged programs when changing the embedded
VM. The loader checks its exact bytes.

## Vectored guest I/O

The host snapshots up to 1024 iovec entries before copying data. It skips
empty entries, stops on a short transfer and returns progress if a later
entry fails. Live stdin and named TCP reads stop after the first nonempty
buffer, so guests must handle short reads. Buffered files can fill multiple
entries. See the [partial I/O model](formal/README.md#partial-vector-io).

## Four-module invoice workload

The loop compiler supports UMULH for checked unsigned multiplication.
See the [upper product proof and workload](formal/README.md#unsigned-high-product).
In the checkout run `RATTLE_DIST=.build/dist node --test test-invoice.mjs`.
This compares results with the independent native workload oracle and
checks that the JIT executes guest instructions. These are functional
checks and are separate from native benchmark timings.

## Register division

The loop JIT handles 64-bit UDIV and SDIV. Division by zero yields zero.
Signed minimum divided by −1 wraps to signed minimum. Run
`node --test test-registers.mjs` after building the interpreter or in the
offline archive. See the [register proof and scope](formal/README.md#register-sequences).
