# A verified arm64 backend, so far

The baseline generator's proof is about a small abstract machine (`../x86/assembler/specs/Machine.antt`), for any processor that follows it. On this branch each of that machine's instructions is a few words of A64, and AnTT checks that an arm64 processor follows them.

| Folder | What it has |
|---|---|
| `model/` | What A64 instructions do: the baseline instruction set and, in `Richer`, additional instructions including the acquire loads and release stores used by both generators. **It is trusted.** Floats follow `logic/semantics/ieee`, and the choice of NaNs Arm's manual. `model/tests/compare.py ANTT` compares it with this Mac's processor, on random instructions and special values, one thread at a time (add `COUNT richer` for the second kind) |
| [Integer flags](model/tests/flags/README.md) | AnTT checks the results and flags for full-flag 64-bit addition and subtraction on X0 and X1. A separate Apple Silicon test runs the same words. |
| [Constants](model/tests/constants/README.md) | AnTT checks MOVN, MOVZ and MOVK, zero-lane omission, and bounds for constant pools. |
| [Relative traces](model/tests/relative/README.md) | AnTT checks which words the baseline jump, conditional jump, address and call templates fetch, and which they read as data. The checks stop at the transfer. |
| [Optimizer instructions](performs/README.md) | Seven single-word cases for 64-bit register instructions with no live flags, assuming the specified word at the program counter. |
| `theory/` | `Chip`: that model as a processor. `Follows`: the proof that it follows the small machine. `AddChecked`: the theorem about one function's code. `Example`: a processor that meets that theorem's assumptions |
| `linking/` | `arm64_implements`: in any loaded program that holds what upstream's `HoldsCode` asks, laid out as `specs/Mapped.antt` says, every function's code implements its MIR |
| `loading/` | `linked_implements`: the file that the linker writes, loaded as its contract says and started as `specs/Started.antt` says, is such a program. `specs/Runs.antt` has `HasCodeOf`, which is what the compiler promises of an executable |
| `witness/` | A program that meets all of that, so the theorem isn't about nothing. It has every routine of the runtime, and `add_checked` |
| `gate/` | `gate.c` stands in for Linux's kernel, by way of macOS's own library, for the linker's own ELF files. Executables no longer have it. **It is trusted** |
| `tests/` | Compiles `add_checked` and runs its code here, for every input that its contract allows |

## Beside upstream's x86-64

The two targets share the sources in `rattle/`, including the abstract optimizer instruction set. The arm64 compiler uses the files in `over/` in place of those at the same paths and omits those that `over/absent` names. `layer.py` lays that tree out as links in `port-macos/build/arm64`. `prove.py` calls it. To build the arm64 compiler's MIR, run `layer.py`, then `port-macos/self.py COMPILER FOLDER port-macos/build/arm64/rattle`. Edit a file in `over/`, or upstream's if both compilers should change.

The assembler in `over/compiler/backend/x86/assembler` writes A64, and is proved to. `prove.py logic`, then `iface`, `contracts` and `theorem` with the crates' names, proves it all on a Mac.

## What is proved

- **The compiler's own link step keeps that promise.** `link_pieces`, `executable_beside` and the rest of `../codegen` have contracts about arm64 code: for any crates that they accept, the bytes that they return have code for each function that does what its MIR says (`HasCodeOf`). What the objects have to hold is `../codegen/common/linked`, which says nothing of a system or of a processor's own instructions. x86's proof that a Linux process then runs the program is `x64_linking`, and arm64 doesn't rest on it. From 21 to 24 December, arm64's `codegen` passed only on results kept from earlier, because it rested on that x86 proof without `prove.py` saying so; since `linked` was split out, it passes from nothing. That includes the runtime for macOS: its contracts say which words each routine has, each call to macOS's library among them (`over/compiler/backend/runtime/specs/Macos.antt`). The slot of each of a program's calls comes from `logic/macos/calls`' table by computation. They don't say what those words do; that is the next section. This is true of any executable that the link step writes, such as the compiler itself. What it leaves to others is the next section. Proved from nothing, 168 of the 213 crates that `prove-all.sh` runs pass here, among them `codegen`, the front end, the interpreter, the CLI, the driver, the prover, the standard library's 7 and arm64's own. 6 fail. 4 are theories of x86 or of a Linux process: `runtime_theory`, `assembler_theory`, `x64_routines` and `x64_encode`. 2, `beside` and `inlined`, state what they build as running on Linux. The 39 that rest on those, `x64_linking`, the MIR passes and the -O3 chain among them, aren't proved here. The 9 that upstream proves and the compiler isn't built from are examples and tests.
- **The standard library calls macOS directly, and its theorem passes.** Its wrappers of macOS's functions, `os::macos`, and their proofs are made from the table by `over/library/std/generate-macos.sh`, as Linux's are from Linux's. Each function's signature is proved against the table in `../../../logic/macos/host`, and what crates assume of it is proved to be the same, by computation. The language's prelude knows macOS's calls, so a contract or a claim can name only those. Files, directories, sockets, pipes, clocks, signals and errors use macOS's numbers, flags and structures, and the contracts about them say so: `open` passes only flags that macOS's table allows, for example, and a directory is read with `getattrlistbulk`. Which calls give or take a descriptor is `../../../logic/macos/descriptors`. No `std::os::linux` is left in it.
- **A whole program's claim is checked, with macOS as its host.** `verdict.py FILE.rt`, once the standard library is proved, proves a program and runs the verdict, which joins each crate's theorem into `IsVerified` of `main`'s contract, and writes the executable. The host is `macos_host` and `known_macos` in `../../../logic/macos/host`: macOS's table, with a fact for each of its functions. A hello-world program and the smoke test of files, threads and sockets pass, and their executables run as the unproved ones do. As upstream's does, `IsVerified` is about what the program's MIR does; the next section says what joins that to its machine code. The loader is Linux's model of a program's arguments and environment, which macOS gives in the same way; `Known.antt` says why.
- **`arm64_follows`: the model follows every instruction of the small machine.** `Syscall` is `BLR X28`, which the model doesn't run: the kernel, or what stands in for it, takes over there. That includes locked updates, floats, and division of 128 bits by 64, which is a loop of 64 steps. The generator's own proof, and that of the tables' code, hold on top of it.
- **`arm64_implements`: every function of a loaded program implements its MIR**, if the program's definitions and layout are what `linking/specs` says. Optimized code and foreign functions may take part, if they come with a proof about arm64. None do yet.
- `a_host` and `add_checked_implements`: there is such a program, with no premise left. The prover assembles the copy, fill, compare and remainder routines and all of the tables' runtime, lays them out, and checks that each is what the generator's specification asks for. The program's one function is `add_checked`, and `is_what_the_compiler_wrote` says that its code is the compiler's, byte for byte. Its MIR there was written by hand. Nothing checks that the compiler's own MIR for it is the same.
- `linked_implements`: what the linker writes is laid out that way. It takes the contract of `link` as it stands, and that theorem passes here too. It leaves the start code to show `Started`: that it fills in the constants' pointers and writes down where the tables go. `can_be_started` says that this can be done for any image.
- `add_checked_returns`: the 41 words that the compiler writes for `add_checked` return `a + b` whenever `a + b < 256`, restore the caller's frame, and change no memory but 104 bytes of stack.

## Running the emitted words on Linux ARM64

On Apple Silicon, prepare the native compiler and source layer as for
`constants.sh`. From the repository root, run
`bash rattle/compiler/backend/arm64/tests/pack-words.sh words.tar.gz`.
It runs the three native tests first, then fixes entry order, permissions,
owner and timestamps so identical inputs and tools give identical archives.
Send only the resulting archive to a
Linux ARM64 worker with Bash, tar and a C toolchain. In a fresh directory run
`tar -xzf words.tar.gz && bash run-words.sh`. For Workpool request
`arch: "arm64"`, `requires: ["bash","cc"]`, one core and 128 MiB. Let
the scheduler select the worker.

The archive contains generated assembly and C reference checks. It exercises
the constant and pool encodings, checked addition, comparison flags and SIMD
mask handling. On CPUs without FlagM, the runner identifies two compatibility
variants. In these fixtures only, X16 is free across CFINV and RMIF and no
relative reference crosses the replacements. The variants use NZCV reads
and writes to toggle or replace C. They do not carry the original machine-code
theorem. The unchanged instructions run on Apple Silicon when packing.

These fixtures test individual instruction sequences. The separate
[Linux bootstrap kit](../../../../port-macos/linux-arm64/README.md)
uses LLVM and a Linux runtime. The [freestanding Linux layer](../../../../port-macos/linux-arm64/NATIVE.md)
also builds the baseline generator, whole-program optimizer and ELF
linker natively. It checks linked arithmetic and every optimizer
replacement for RMIF. The optional [translation validator](model/tests/flags/src/Translation.antt)
compares selected u64 expressions with optimized symbol bytes at the
link address and at arbitrary load addresses. These proofs cover those
functions and transformations. The optimizer as a whole remains unproved.

## What runs

These are tests, and no proof.

- **Constants on Apple Silicon.** Run `rattle/compiler/backend/arm64/tests/constants.sh`
  with the same compiler and layer as the branch test. It decodes the encoder's
  single-word MOVN results for both halfword positions and every destination
  X0–X30. It also feeds synthetic lines through the optimizer's encoder and
  relocator. The native harness executes representative constants and both
  pool references from each layout, including the last in-range address,
  the first out-of-range address and cascades with local branches.

- **Local branches on Apple Silicon.** With the native compiler and source layer
  built, run `rattle/compiler/backend/arm64/tests/local_branches.sh`. The test
  passes synthetic items through the optimizer's label checks and assembler.
  It checks emitted words at both limits of a conditional branch and just
  beyond them, where the opposite condition skips a longer jump. It also
  checks cascades where expanding one branch changes another's reach.
  The unconditional jump still has a signed 26-bit word displacement.

- **Carry after floating comparisons on Apple Silicon.** With the native compiler and
  its source layer built, run `rattle/compiler/backend/arm64/tests/float_carry.sh` from
  the repository root. The test feeds synthetic lines through flag liveness, fusion
  and encoding. It runs the emitted words against a C reference for both float widths,
  including signed zeros, infinities and NaNs. A bare FCMP leaves C set on unordered
  inputs. ADC and SBB need C clear in that case, even after a conditional set,
  conditional move or INC. The test checks both paths of conditional branches
  with clang resolving local labels. When an integer comparison replaces carry
  before ADC, the floating comparison should still use the shorter encoding.
  A comparison followed by a folded BSL and a sign gather checks all 256
  byte values for stale mask information.
  These tests do not establish which sequences the instruction selector produces.

- **Scalar atomics on Apple Silicon.** After building the native compiler and its source layer, run
  `RATTLE="$PWD/port-macos/build/native-o3/rattle" python3 port-macos/test-atomic.py` from the repository root.
  The test checks a signed helper in baseline, optimized, specialized and mixed builds. It looks for
  the eight ordered accesses inside the final executable. The window from the first distinctive
  constant through the fourth load must be straight-line code. Only immediate loads, register
  moves, stack accesses and widening instructions from the supported layouts can appear between
  ordered accesses. In-memory controls check truncation, a displaced load, an extra ordered load,
  a conditional branch and a duplicate anchor. This check does not recover function boundaries
  or establish pointer provenance. Separate same-width helpers write four
  distinct values, including a high bit, and return each load widened to u64. The driver checks the
  ordered results, the caller's independent readback of the slots and adjacent guard words, and the
  result of a bounded two-thread message exchange.
  The baseline ABI passes the address in X7, the store value in X6 and the load result in X0.
  The generator uses LDAR for atomic loads, including the initial read of a retry loop, and STLR for
  release stores. Sequentially consistent stores retain the existing swap path. Ordinary loads and
  stores keep their original encodings.

  To exercise a per-function fallback, build a second compiler from a disposable copy of the same
  sources. In `compiler/backend/codegen/optimizing/src/lib.rt` in that copy, change the condition on
  the `return Err(Declined::CannotStart)` branch to `true`. Set `RATTLE_DECLINING` to this compiler
  in addition to `RATTLE` above. The test uses it only to generate the helper object, checks the
  decline note for `helper::probe` and links with the original optimized caller and libraries.
  `--no-fallback` controls build retries. It still permits a baseline generator for individual functions.

- **The compiler writes ordinary macOS executables, which macOS's own loader starts.** They are signed with no identity, stand alone, and take no tool of Apple's to make. The linker's three segments are three segments of the file, with the bytes and the distances that its proof is about (`over/compiler/cli/src/mac.rt` and `macho/src/lib.rt`). There is no launcher in them. The runtime calls macOS's library, through a table of pointers that macOS's loader fills in at the linker's `LocalsEnd` (`over/compiler/backend/runtime/src/macos.rt`): `mmap`, `pthread_create`, `os_sync_wait_on_address` and the like. A program's own calls go to the functions of `../../../logic/macos/calls`, a table that `tests/headers.py` compares with Apple's headers. `runtime/tests/macos/check.py` compares the words of each routine, and of each of the runtime's own calls, with clang's. `cli/tests/macho/check.py` runs what the writer makes of five layouts. `port-macos/build-arm64.sh` builds the compiler, and `port-macos/compile.sh [--proved] FILE` compiles a program with the whole standard library.
- **The compiler builds itself with its own generator,** with no LLVM and no C in it: `port-macos/build-native.sh`. AnTT, which is Rust, is a library beside it, `libantt_link.dylib`, whose functions macOS's loader binds in the same table as libSystem's, past them. The compiler calls them through adapters that it writes for Apple's convention (`over/compiler/backend/abi/ffi/adapters`), as it does for any program that `link --image` joins to a library. The compiler that it makes of itself is the same, byte for byte, as the one that the LLVM port makes, built either way. Building the whole compiler, 209 crates, takes the LLVM port 9 seconds, a compiler built with `-O3` 52, and one built with `--baseline` 208.
- `gate/build.sh` builds the gate, which runs the linker's own ELF files.
- Of the 748 test programs of `port-macos/differ.py`, 729 print what they do on x86-64 Linux and end the same way, with `-O3`. Of the rest, 10 use `std::os::linux`, which macOS has no more than Rust's std does. The others print macOS's own numbers or texts for errors, the path that a Unix socket's address holds on macOS (104 bytes, not 108), or `aarch64`; or they ask macOS for what it refuses, as a multicast from a socket on the loopback is (C gets the same error); or the x86 run they are compared with failed under Rosetta.
- The bootstrap compiler, compiled this way, compiles itself again: 76 crates, and all 229 files are the same as from a native compiler.
- `build --unproved -O3` uses upstream's whole optimizing generator, and writes each of its instructions as words of A64 that do the same (`over/compiler/backend/x86/encode`). **That code has no proof yet.** So any other step takes the baseline generator for `-O3`, after all of upstream's passes over MIR.
- The same 739 tests pass that way. The bootstrap compiler, built so, compiles itself again with the same 229 files.

| Seconds | LLVM port | `--baseline` | `-O3`, proved generator | `build -O3` |
|---|---|---|---|---|
| The bootstrap compiler, on 8 crates | 6.8 to 7.6 | 140 | 33 | 3.3 to 3.9 |
| A sieve and integer arithmetic | 0.20 | 1.56 | 0.98 | 0.23 |
| Hash maps, B-trees and formatting | 0.13 | 5.96 | 1.20 | 0.14 |
| A product of matrices | 0.026 | 2.22 | 0.79 | 0.029 |

The LLVM port compiles each crate alone, with no optimization across them, which the last column has. That matters most for the first row.

## What isn't

- **The runtime.** Its contracts say what code each routine is, and nothing says what that code does. No start code is shown to give `Started`, and no routine to do what the theorem about a process needs. Upstream's proofs of that are in `../runtime/theory`, over Linux's kernel as an interface, and about Linux's routines, so they don't apply to these. `WAITS` in `prove.py` leaves them out, and nothing that is proved here uses them. What is needed is the same over macOS's library: a model of what `mmap`, `pthread_create`, `os_sync_wait_on_address` and the rest do, which would be trusted as Linux's interface is, and proofs that the routines meet it.
- **The process.** Upstream's theorem is about all that a process does, and so about `main`'s contract. `HasCodeOf` is about each function's code.
- **The loader is the model of x86's Linux**, the one that the linker's contract uses. It takes only ELF files for x86. `loading/specs/Image.antt` is all that the proof needs of a loader, and names no system, but nothing gives it for arm64's Linux or for macOS yet.
- **The passes over MIR.** With `-O3`, each function's code does what the *optimized* MIR says. That this MIR does only what the program's own may is proved in `../passes`, and the logic for it checks here. But upstream joins the two by what a whole process does, so `../build` and the passes' crates don't check here yet.
- **The optimizing generator.** The [integer proofs](performs/README.md) cover selected cases of `exec` in `x86/inst/specs/Exec.antt`. Remaining work includes showing that the encoder writes the specified words, that `emit/src/flags.rt` preserves every flag a later instruction reads, and that the proofs in `emission/` hold for the arm64 processor.
- The generator for quick builds still writes x86, so a build with no level is optimized as `-O3` is. A `BL` or a `B` in optimized code reaches 128 MiB. Past that, the `link` step gives each a stub after its function that reaches 4 GiB, before it links (`over/compiler/backend/object/src/stubs.rt`, whose fields and stubs `object`'s theorem covers). The link itself adds none, so its theorem is about the code that runs. `build` refuses optimized code of 128 MiB or more, since its optimized code reaches the link inside the backend. The compiler, at `-O3`, has 499 MiB of code.
- **Foreign code on macOS** is a library that the program calls. C can't call a program's code yet: `link` refuses an export or a callback. A variadic function can't be called as upstream's README says, by declaring it once for each list of arguments: Apple's convention passes all that follows `...` on the stack, and the declaration doesn't say where that starts.
- **What the Mach-O file says.** `over/compiler/cli/src/mac.rt` and the crate `macho` that writes the file are proved to end, never panic and only allocate, and `write` to give the file its spec names. That macOS loads it as the linker's program, by the model of `process/src/Loading.antt`, is proved in `macho/reads`: `mac-image` and `elf-entry` give the program's bytes, their pages' rights and the entry in a process that dyld starts. What is left of step 3 of [PROCESS.md](PROCESS.md) is the join with the runtime and start code. `process/tests/start/check.py` tests the model's reading of one program under lldb.
- **The macOS file.** The table of macOS's functions is trusted, as Linux's table is upstream, and so is the model of a macOS process in `process/`. Nothing proves yet what the runtime's calls to macOS's library do.
- **The table is trusted**, as Linux's is: what each function of macOS's does with a program's memory, and what it may answer. `tests/headers.py` checks each row's arguments, sizes and numbers against Apple's headers, and nothing checks what the functions do. `sendmsg` and `recvmsg` take Linux's meaning, which macOS's 48-byte `struct msghdr` fits; the comment in `SystemCalls.antt` says why that is only ever stricter.
- **50 of upstream's proved crates don't pass.** Five are about x86's bytes and an x86 processor (`parts`, `x64_performs`, `x64_routines`, `x64_assemble_theory`, `x64_layout_theory`), which this compiler doesn't write: its encoder writes A64 for the same instructions. Their counterparts for arm64 are the generator's proofs that `performs/` begins. Five rest on the model of an x86 Linux process (`linux`, `x86_processor`, `assembler_theory`, `runtime_theory`, `beside`), and so does `inlined`'s lemma about executables. The other 39 rest on those, which includes every pass over MIR, as the item about them says.
- **`build` doesn't run the verdict**, as upstream's doesn't: a build writes an executable with no verdict, and needs `--unproved`. Bazel's rules run `verdict` on each crate's theorem; here `verdict.py` does.
- A few of Linux's own functions are left out on macOS: `read_vectored_with` and `write_vectored_with`, which take Linux's `RWF_` flags, abstract names of Unix sockets, and `statx`. `env::home_dir` reads `/etc/passwd` when `HOME` is unset, and macOS keeps most users elsewhere.
- **The compiler that starts the build** is built through LLVM, by `port-macos/build-arm64.sh`. Its own calls go through `port-macos/rattle-arm64/src/runtime-macos.c`, which passes each to libSystem and is made from the same table by `macos-calls.py`. The compiler that it builds builds itself the same, byte for byte, with Rattle's own generator.
- The target in the MIR's declarations is still `x86_64`, which is where its layouts and its page size come from.
- **Threads.** `refinement/threads` assumes x86's memory order. The ordered scalar instructions above do not establish that assumption for a concurrent program. The model describes instruction effects, not all hardware interleavings. The proof that a locked update is atomic is about the model, which the comparison with the processor doesn't test.
