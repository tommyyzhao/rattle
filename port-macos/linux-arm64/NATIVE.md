# Freestanding Rattle on Linux ARM64

The experimental compiler implements interface, bodies, baseline object and
unproved link steps. Its assembler, ELF linker and application runtime are
built from Rattle sources. It supports little-endian Linux AArch64 with
4 KiB or 16 KiB pages. The entry stub exits with status 126 on other page
sizes. Use trusted inputs. Hosted images, Windows and the full proof CLI are outside this port.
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

### Repeated release builds

Set `RATTLE_OBJECT_CACHE` to a private, trusted directory to reuse the
optimized object when the compiler, options and every MIR input match.
This option requires Python 3.9+. It runs source checks and the linker
every time. A hit skips whole-program optimization and replays its notes.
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
rattle-linux/compile-native.sh "$l/witness.rt" witness
python3 "$l/witness.py" witness
```

The replay suite uses the Rust references described in [README.md](README.md)
and independent corpus oracles. Source paths can occur in diagnostics
embedded in code. Use consistent absolute input paths for byte comparisons.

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

This checks the exact text of `add_words`, `difference`, `product` and
`larger` against core contracts with the macOS seed prover, substituting an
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
controls. The linked witness additionally matches every word of two
specific function symbols to proof inputs. The O3 checks match the remaining
addition after inlining and three functions from `wordmath.rt`. There is no general proof of
source elaboration, pass selection, code layout, the syscall adapter,
concurrent execution, ELF loading or the entire compiler executable.
