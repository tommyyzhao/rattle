# Rattle programs under WebAssembly

If using the offline ZIP, extract it locally first. Use **Upload Files**
in Vibe Work to attach the six JavaScript modules
`rattle.mjs` and `data0.mjs` through `data4.mjs`. Ask Work to use the
original attachments in its Linux sandbox, keep them together and run
these commands. Use a persistent process for the compile if the shell has
a short timeout. Node is the only runtime dependency.

```sh
node rattle.mjs example > sample.rt
node rattle.mjs compile sample.rt sample.wasm
node rattle.mjs run sample.wasm 10
```

The result is `sum(10) = 88`. Change the source and compile again. For a
multi-file crate, name the program root first and list its other source
files after the output path. They must be under the root file's directory.
The compiler reads only the supplied files and its own kit. The run step
needs just the CLI and the application Wasm. If Vibe resets its working
directory, ask it to copy the six original uploads into a new directory.
Save any source and generated programs you want to keep separately.
Run `python3 check.py .` from the extracted ZIP for the complete test,
including the two-file example and a compiler error. Only the test uses Python.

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
calls. It has no native filesystem access through guest paths, networking,
thread scheduling or general floating-point support. The CLI supplies
empty stdin and captures no guest file outputs except build products.
Mappings are reclaimed when an instance ends. There is a 64 MiB guest
stack, a 100 billion instruction limit per invocation, a 124 MiB limit on
embedded program segments and a Wasm32 address space. Only the baseline
path is supported. Unsupported instructions or operations can trap.

## Build the offline package

From this directory, with Rust's `wasm32-unknown-unknown` target installed
and a matching unpacked [kit](../linux-arm64/NATIVE.md), choose a new output
directory. Keep the kit's LICENSE, NOTICE and notices tree when distributing
the modules.

```sh
sh build.sh
node resources.mjs /path/to/rattle-linux .build/dist
python3 package.py .build/dist
python3 check.py .build/dist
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

## End-to-end check, 2026-12-30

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
