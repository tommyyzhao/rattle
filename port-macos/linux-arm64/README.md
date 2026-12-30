# Rattle on Linux AArch64

This experimental bootstrap kit builds single-crate programs from source
on Linux ARM64. Once the kit is linked, the worker runs every compilation
stage locally. It needs neither a Mac connection nor Rust to compile an
application. The Linux tests use separate Rust reference binaries.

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
objects with the static MIR translator, std interfaces, MIR and C runtime.
Split IR generation spools completed chunks to an unlinked temporary file
in the output directory and releases the MIR before resolving headers.
Budget scratch disk for another copy of the IR during that phase.
Single-module application builds never create the spool.

## Use on a worker

Use native Linux AArch64 LP64 with a 4 KiB or 16 KiB page size, Bash,
GNU coreutils, GCC with libc development files, and LLVM 19 `opt` and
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
The quick pipeline promotes aggregate locals, removes common expressions
and simplifies branches. Release uses LLVM's default O2 pipeline. Both use
the AArch64 backend at O2, link a position-independent ELF executable and
publish it only after a successful link. The frontend runs with a 64 MiB
stack limit. A worker with a smaller hard stack limit cannot run the driver.

## Replays

On the build host, `bash port-macos/linux-arm64/references.sh` writes
`port-macos/references.tar.gz` with the three static Rust references.
Stage the two archives, `port-macos/linux-arm64/{test.py,system.rt}`,
`port-macos/test-{rate,term,budget}.py`, `port-macos/replay_checks.py`
and `port-macos/examples/{rate,term,budget,handles}`. With Python 3 and
readelf available, link the kit as above and run from the workspace root.

```sh
tar -xzf references.tar.gz
python3 port-macos/linux-arm64/test.py linux-kit .
python3 port-macos/linux-arm64/test.py linux-kit . --release
```

For Workpool request native arm64, Bash, cc, Python 3, one core and
720 MiB with LLVM and binutils available. Leave placement automatic.
The tests compare outputs to independent integer and state-machine
oracles, check streaming I/O and invalid inputs, execute argv, metadata,
heap and thread operations, and inspect ELF load permissions.

## Scope

* The Rattle frontend calls the repository's parser, resolver, type checker,
  borrow checker and MIR writer. The bootstrap uses the **x86_64-linux**
  source configuration and LP64 layouts. Target-specific cfg and architecture
  intrinsics can therefore select the wrong implementation. Use portable
  sources. There is no `--target aarch64-linux` in the self-hosted CLI yet.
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
