# Rattle on macOS

A native arm64 Rattle compiler for macOS, whose programs are native arm64 executables. This is an unofficial port of [anthropics/rattle](https://github.com/anthropics/rattle), from its commit `3237c149`.

**The arm64 machine code is not verified.** Rattle's proofs stop at MIR here, and what turns MIR into arm64 is only tested. See [Limits](#limits).

```sh
./build.sh                           # makes dist/
```

```sh
dist/bin/rattlec hello.rt            # writes ./hello
dist/bin/rattlec --run hello.rt      # compiles it and runs it
dist/bin/rattle                      # the whole compiler, with the prover
```

`rattlec` needs Xcode's command line tools, for `clang`. The build also needs `rustup`, which fetches the nightly that AnTT names.

## How it works

1. `rattle bodies`, the compiler's own front end, takes source to MIR. It is the real compiler, with no change to its source.
2. `rattle-arm64` reads that MIR with the standard library's, and writes LLVM IR. It copies each generic function for each list of arguments, so it needs none of the tables that Rattle's x86 code builds at run time. A `dyn`'s hidden types are found by comparing its table with each that the program has.
3. `clang` optimizes that and links it with `runtime.c`, which starts the program and its threads, and answers Linux's system calls by macOS's.

| File | What it has |
|---|---|
| `rattle-arm64/src/mir.rs`, `file.rs` | MIR, and the `.bodies` files that hold it |
| `rattle-arm64/src/types.rs` | Concrete types, witnesses and layouts, from the rules in `logic/semantics/language/src/Layout` |
| `rattle-arm64/src/arith.rs`, `body.rs`, `emit.rs` | Operators, function bodies, and the program around them |
| `rattle-arm64/src/runtime.c` | What a program needs from macOS |
| `antt-link/` | AnTT and its facade, as a static library that the compiler links |

## Building

`build.sh` makes `dist/` from `seed/mir`, the MIR of the compiler. If that is missing, `fetch-seed.sh` downloads it from this fork's releases and checks its SHA-256. Then it has the new compiler compile its own source, and compares.

The seed came from the x86-64 bootstrap, which takes hours in Docker: `stage1.sh` (native, in an arm64 container), `stage3.sh` and `bodies.sh` (under Rosetta). Once there is a native compiler, `self.py` writes the same files in seconds. `seed/generated` has the three sources that Rattle's own build computes with AnTT. After a change to the compiler's source it needs making again, as `generate_sources` in `rattle/bootstrap/steps.sh` does.

## Tests

- `samples-mac.sh` compares the programs in `tests/first_programs` with their expected output.
- `differ.py` compiles test programs both natively and for x86-64 Linux, runs both, and compares them. It needs Docker. Of 748 programs, 10 differ: 5 use calls or socket options that are only Linux's, 2 don't run under Rosetta, and 3 depend on the type depth, on where pages lie or on multicast.
- `prover-mac.sh` runs the prover's own tests, in `tests/prover`.
- `elf.sh` has a native compiler build x86-64 Linux executables, which can be compared with those of the original.

## Limits

- **No theorem covers native code.** Rattle proves things of a program's MIR, and its x86 backend is proved to keep them. This backend, LLVM and `runtime.c` are only tested. `rattle verdict` still writes x86-64 Linux executables.
- System calls that `runtime.c` lacks fail with `ENOSYS`, and `rattlec` warns of them. It lacks `epoll`, `inotify`, `io_uring` and whatever else is only Linux's.
- `std::env::consts::ARCH` still says `x86_64`, and `target_os` is `linux`.
- A call through an `extern "C"` pointer isn't translated, nor is a program's own C or Rust import.
- The SHA-256, gather, scatter and masked memory operations aren't translated. No source lowers to them yet.
- A type that nests more than `--max-type-depth` deep aborts on x86-64, and may just work here.
- An `asm fn` is x86-64's, so it can't run here.

## Changes outside this folder

AnTT tells its builds apart by the executable's build id, which it read through `/proc`. On macOS it now reads the executable's `LC_UUID`, in `antt/crates/antt-process-sys` and `antt-elab`. Without that, one step couldn't read a proof that another wrote.
