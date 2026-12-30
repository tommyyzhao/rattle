# Rattle on Linux AArch64

The [freestanding compiler](NATIVE.md) emits Linux ARM64 machine code,
links ELF executables and can rebuild itself using Rattle alone after
bootstrap. The [AnTT-hosted CLI](CLI.md) adds a native Linux compiler
driver, single-process builds and source proof steps. Both are experimental.
The instructions below cover the separate LLVM path.

This experimental bootstrap kit builds single-crate programs from source
on Linux ARM64. Once the kit is linked, the worker runs every compilation
stage locally. It needs neither a Mac connection nor Rust to compile an
application. The Linux tests use separate Rust reference binaries.

## Application-only archive

If you have `rattle-linux.tar.gz`, extract it on a compatible GNU/Linux
ARM64 worker with GCC, libc development files and LLVM 19 as described
below. The archive includes a linked frontend, translator, runtime object,
standard library and driver. It omits the bootstrap objects and sources.
It does not need the initial link step.

```sh
tar xzf rattle-linux.tar.gz
rattle-linux/compile.sh --release hello.rt hello
./hello
```

To make this archive from a linked kit in a checkout, run
`bash port-macos/linux-arm64/pack.sh rebuilt rattle-linux.tar.gz` on Linux.
Use a new archive name. A natively built translator may require the build
host's glibc version. Use a matching system on the worker.

## Build the kit once

Use an existing Rattle seed that accepts the current Linux library and
compiler sources, including `interface --codegen-output`. The seed and
its adjacent AnTT library must be usable on the build host. The commands
below were run with an Apple Silicon seed, stable Rust with the musl
target and Clang with an AArch64 backend. Start at the repository root.

```sh
rustup target add --toolchain stable aarch64-unknown-linux-musl
export RUSTUP_TOOLCHAIN=stable
python3 port-macos/linux-arm64/bootstrap.py "$RATTLE" linux-kit
COPYFILE_DISABLE=1 tar -czf linux-kit.tar.gz linux-kit
```

The destination must be new. The build translates the frontend's crate
closure to LLVM IR, compiles its modules serially, and packages the
objects with the static MIR translator, standard library sources and C runtime.
The split Linux frontend uses inlining hints and Clang O1 to avoid forced
expansion of large modules. Single-module applications keep the regular
inlining policy.
Split IR generation spools completed chunks to an unlinked temporary file
in the output directory and releases the MIR before resolving headers.
Budget scratch disk for another copy of the IR during that phase.
Single-module application builds never create the spool.

## Use on a worker

Use native Linux AArch64 LP64 with a 4 KiB or 16 KiB page size, Bash,
Python 3.9+, GNU coreutils, GCC with libc development files and LLVM 19 `opt` and
`llc` on PATH. The kit accepts trusted inputs only. On Debian the
versioned LLVM tools are normally under `/usr/lib/llvm-19/bin`. Keep
the toolchain in the job workspace or a Workpool warm directory on shared
machines. The scripts do not install software.

```sh
tar -xzf linux-kit.tar.gz
bash linux-kit/link.sh
linux-kit/compile.sh hello.rt hello
./hello
linux-kit/compile.sh --release hello.rt fast
./fast
```

Run the link step once in a fresh kit before starting concurrent builds.
This also builds the seven library crates for ARM64 with the new frontend.
Keep the linked kit and the toolchain immutable during use.
The quick pipeline promotes aggregate locals, removes common expressions
and simplifies branches. Release uses LLVM's default O2 pipeline. Both use
the AArch64 backend at O2, link a position-independent ELF executable and
publish it only after a successful link. The frontend runs with a 64 MiB
stack limit. A worker with a smaller hard stack limit cannot run the driver.

## Rebuild the frontend from source on Linux

With the linked kit and this checkout on the worker, run from the repository
root. Use a fresh destination for each run. Budget one core, at least
1.5 GiB of memory, a 64 MiB stack limit and 2 GiB of scratch space.

```sh
python3 port-macos/linux-arm64/self-host.py linux-kit rebuilt
rebuilt/compile.sh --release hello.rt hello
```

The first generation uses the seed frontend. The second uses the frontend
just built. Both compile the same 78-crate closure with `--target aarch64-linux`.
The script compares the complete sets of interfaces, layouts, MIR, LLVM
modules, object files, runtime object and linked frontend byte for byte.
It publishes the second kit only on success. This tests reproducibility
within a build on one machine and toolchain.

Older seeds do not understand the new target. Stage zero uses their
x86_64-linux configuration. Subsequent generations use temporary copies
of the compiler crate roots to add ARM Linux to their explicit target
lists. Application sources never go through that adjustment. Crates
without an explicit list opt in only when compiled for ARM Linux, provided
their dependencies support it. Existing target tags 0–2 are unchanged.
The CLI accepts tag 3 for ARM Linux only for interface, codegen-interface
and bodies, so a proof or native linker for another host cannot be selected.

By default both generations share the seed's Rust MIR translator. Pass
`--rebuild-translator` to build it locally from source with Rust 2024
before starting both generations. The frontend is written in Rattle.
The translator, LLVM, C runtime and system linker remain outside the
Rattle self-build and its proof boundary.

## Repeated builds

```sh
export RATTLE_OBJECT_CACHE="$HOME/.cache/rattle/llvm19"
rebuilt/compile.sh --release hello.rt hello
rebuilt/compile.sh --release hello.rt hello
unset RATTLE_OBJECT_CACHE
```

The optional cache requires dynamically linked Bash, opt and llc, and
`ldd`. Use a private, trusted directory on the same machine. A checksum
detects accidental damage. Anyone who can write that directory can supply
machine code. Remove the directory when replacing the toolchain.

Each invocation checks source, produces MIR and links a fresh executable.
The cache skips translation, optimization and code generation when the
application and library MIR, translator, backend script, options, tool
identities and shared library metadata match. Misses compile snapshots of
the MIR. Publication uses atomic replacement. One entry is retained per
crate name and optimization mode, so unrelated programs with the same
name may evict each other. The cache does not accelerate a cold build.

## Replays

On the build host, `bash port-macos/linux-arm64/references.sh` writes
`port-macos/references.tar.gz` with the three static Rust references.
Stage the two archives, `port-macos/linux-arm64/{test.py,test-cache.py,bench.py,system.rt}`,
`port-macos/test-{rate,term,budget}.py`, `port-macos/replay_checks.py`
and `port-macos/examples/{rate,term,budget,handles}`. With Python 3 and
readelf available, link the kit as above and run from the workspace root.

```sh
tar -xzf references.tar.gz
python3 port-macos/linux-arm64/test.py linux-kit .
python3 port-macos/linux-arm64/test.py linux-kit . --release
python3 port-macos/linux-arm64/test-cache.py linux-kit
python3 port-macos/linux-arm64/bench.py linux-kit --refs .
```

Omit `--refs .` to time native rustc too. Add `--previous OLD_KIT` to time
a previous release driver. The benchmark compares every runtime sample
to the independent oracles and checks cached executables against a fresh
release build. It reports individual build times, five warm builds and
six runtime samples per executable as JSON lines.

For Workpool request native arm64, Bash, cc, Python 3, one core and
1 GiB with LLVM and binutils available. Leave placement automatic.
The tests compare outputs to independent integer and state-machine
oracles, check streaming I/O and invalid inputs, execute argv, metadata,
heap and thread operations, and inspect ELF load permissions.

## Scope

* The Rattle frontend calls the repository's parser, resolver, type checker,
  borrow checker and MIR writer. Applications use ARM64 Linux cfg values
  and LP64 layouts. The bootstrap frontend supports interface and bodies.
  Use the driver to link applications. There is no native ARM64 Linux
  verdict or full `rattle build` support yet.
* The translator emits generic AArch64 Linux IR and refuses diagnosed
  translation problems. The runtime implements the calls listed in
  [runtime.c](runtime.c), translates open flags and file metadata, and uses
  Linux futexes and pthreads. On 16 KiB kernels it declines remapping so
  the heap uses its copy fallback. This covers only part of std. Signals,
  networking, foreign functions and stack overflow recovery are incomplete.
* This kit is unverified. It uses LLVM and the system linker. The proofs for
  Rattle's own ARM64 instruction encoder do not establish correctness of
  these binaries. LLVM IR checks and differential replays serve different
  purposes from a proof of optimized code.
