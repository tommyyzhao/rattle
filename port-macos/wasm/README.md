# Rattle programs under WebAssembly

If using the offline ZIP, extract it locally first. Use **Upload Files**
in Vibe Work to attach the six JavaScript modules
`rattle.mjs` and `data0.mjs` through `data4.mjs`. Ask Work to use the
original attachments in its Linux sandbox, keep them together and run
these commands. Use a foreground shell with enough time for the first build. Node is
the only runtime dependency. The CLI and the runtime are versioned
together, so keep the six files from one build together.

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

### What is reused

After reading the library, the object step can save the guest registers
and nonzero memory pages immediately before its first source lookup.
A later build with the same compiler arguments repeats that lookup with a
fresh in-memory filesystem, including any additions or deletions. The
link step always starts from scratch on edits. One successful application
is cached by the root and every supplied path and file digest. The caller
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

This is a compatibility runtime. ARM64 instructions remain in the program,
and speed reflects interpretation. The native backend's proofs do not
extend to the interpreter. The command uses the native kit's unproved link
and the same checks and cast options as its shell driver. There is no AnTT
proof check or self-hosted bootstrap here. The direct Wasm emitter for eight
leaves below is a separate experiment.

Use trusted inputs. The VM implements the single-threaded integer and
memory instructions used by these builds, with a limited set of Linux
calls. Guest paths stay in memory. Networking, thread scheduling and
host file persistence are unsupported. The interpreter includes the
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

## Build the offline package

From this directory, with Rust's `wasm32-unknown-unknown` target installed
and a matching unpacked [kit](../linux-arm64/NATIVE.md), choose a new output
directory. Keep the kit's LICENSE, NOTICE and notices tree when distributing
the modules.

```sh
sh build.sh
node --test test-vm.mjs
node resources.mjs /path/to/rattle-linux .build/dist
python3 package.py .build/dist
python3 check.py .build/dist
```

The kit manifest records each module digest and a digest of the uncompressed
compiler and library. The loader reads the data modules without executing
them. The checks detect mismatched files. They do not authenticate the
publisher. Distribute trusted copies of the CLI and the ZIP.

```sh
node .build/dist/rattle.mjs compile sample.rt .build/dist/sample.wasm
node --test --test-concurrency=1 test-session.mjs test-worker.mjs test-cache.mjs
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

Only the six .mjs files are needed for use. The generator compresses the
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
