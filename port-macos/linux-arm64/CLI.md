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
machine verdict. The ABI test deliberately creates a mismatched copy of
the installed image and expects the host to reject it.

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
`--bootstrap`. The Rust AnTT host is a fixed dependency. It is never
rebuilt by Rattle. Identical generations can reproduce the same bug.

Run the following from the original repository on Linux ARM64, with the
paths adjusted to point at the build and a native AnTT checker. The
installer copies third-party notices from this checkout.

```sh
l=port-macos/linux-arm64
python3 "$l/install-cli.py" ../built ../built ../rattle-linux-cli
python3 "$l/prove-witness.py" ../built/rattle-host rattle --target aarch64-linux
python3 "$l/verify-cli.py" ../built/rattle-host rattle ../built ./antt-linux ../certified
```

The last command starts with empty proof and output directories. It checks
Linux logic, core contracts, three example crates without the I/O driver,
and eight changed expressions that must fail. It compiles the same examples
including their I/O drivers, validates eight optimized leaf functions and
generates small standalone Linux executables with checked file bytes and
postconditions. The source and machine checks share the same source files.
They rely on the small expression and contract parser, the machine model,
AnTT, Linux loading and the syscall ABI. See [NATIVE.md](NATIVE.md) for
the input and exit protocol. The original I/O drivers, arbitrary programs,
optimization passes and compiler executable have no general correctness proof.

## Host boundary

The static musl host maps its sibling `rattle-compiler.elf` and supplies
a separate virtual Rattle stack in X4. The real stack and initial thread
TLS remain available to Rust. X27 holds the generated AnTT function table
and X28 the Linux syscall adapter. The linker requires the exact ordered
table and appends it to the image. The host checks that trailer before
entry. This detects accidental mismatches. It does not authenticate code.
Do not execute the compiler image directly or mix files from different
builds. The installed binaries and generated programs are experimental.
