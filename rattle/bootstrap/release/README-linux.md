# Rattle compiler for Linux x86-64

This package includes the Rattle compiler and its compiled standard library. `BUILD-INFO.md` lists the declared source revision, compiler digest and packaging policy.

## Try it

    tar xf rattle-x86_64-linux.tar.gz
    cd rattle-x86_64-linux
    ./verify.sh
    ./build.sh hello.rt
    ./hello

It prints `Hello from Rattle (15 letters)`.

Compare the tarball with the release's external `SHA256SUMS` before unpacking it. In a fresh directory, `verify.sh` checks the regular files against the inner manifest and checks all seven relative links from `std/NAME.rts` to `NAME.rto`. Run it before creating extra files such as `hello`. It requires Bash, GNU findutils, coreutils and `cmp`. A package's own checks cannot establish its origin.

`./build.sh PROGRAM.rt [OUTPUT] [OPTION]...` compiles one file that uses the standard library. The program's crate is named after the file, as rustc does it, with a `_` in front if the name starts with a digit (`01_fizzbuzz.rt` is the crate `_01_fizzbuzz`, and the program is still `01_fizzbuzz`). `./rattle --version` says which commit the compiler was built from. `-O3` runs every optimization pass, and `--watch` builds again whenever the file changes. `./rattle --help` lists the steps and options.

You need Linux on x86-64 with AVX2, as the project's README asks, and Bash. It was run on bare Ubuntu 24.04, Debian 12 and Fedora 41 images with no compiler, Python or Rust installed: `hello.rt` and three more programs (file read and write, four threads, a TCP echo on 127.0.0.1) built and ran. Nothing is fetched from the network.

## What a build here means

- **`build.sh` checks no proof.** It runs `rattle build --unproved`, so no contract of your program is checked, and the note that each build prints says so. The project's README says of such builds that Rattle makes no guarantees for them, and that even safe code can corrupt memory.
- **It checks each index, sum, difference, product, division and shift as the program runs**, as Rust's debug build does. A check that fails ends the program with `SIGILL` and a message on standard error that names the file and the line. `--unchecked` leaves the checks out. `as` and float operators are not checked.
- **What a verdict is.** On Linux the compiler can prove a program: `rattle prove` and `rattle verdict` check the proofs next to a program's code and write a verdict, a statement that the machine code meets the program's contract, under the model of x86 and Linux and the assumptions of `rattle/docs/THREAT_MODEL.md` in the repository. A verdict needs the proofs of the standard library too. They are the proof kit, the folder `prove/`. If this package has it, `cargo-rattle new`, `run` and `prove` take you to your first proof, and `rattle/docs/FIRST-PROOF.md` in the repository says how. If it doesn't, use the repository's own route through Bazel: see `rattle/README.md` there ("Getting started").
- **The compiler itself is not verified.** It links AnTT, which is written in Rust, and it was built without checking proofs. The repository's `rattle/README.md` and `rattle/bootstrap/README.md` say what is trusted.
- **Windows is a different package, and nothing in it is proved.** The compiler for Windows has no model of Windows, so a program made there has no verdict at all.
- **One file at a time.** For a program of several crates, give `rattle build` each crate as `NAME=ROOT,DEPENDENCY,...`, as `build.sh` does for one.
- **Rattle is not Rust.** It looks like Rust, but some Rust code is refused. `rattle/docs/GUIDE.md` in the repository is the place to start.

## What is in here

| File | What it is |
|---|---|
| `rattle` | the compiler |
| `std/` | the standard library's seven crates (`core`, `os`, `access`, `heap`, `global`, `alloc`, `std`), compiled at `-O3` by `make-std.sh`, and the contracts of its traits' methods (`contracts.jsonl`, for `cargo rattle contracts`) |
| `build.sh` | compiles one program |
| `make-std.sh` | builds `std/` again from a checkout: `./make-std.sh PATH/TO/rattle` |
| `hello.rt` | the example |
| `licenses/` | the license and notice files of the repository, and those of the Rust crates that are linked into the compiler |
| `BUILD-INFO.md` | build inputs and checksums of regular payload files |
| `verify.sh` | checks the unpacked file inventory and standard library links |
| `SHA256SUMS` | the checksum of every other regular file |

## License

Apache License 2.0, as the repository: `LICENSE` and `NOTICE`. Rattle is Anthropic's work, and this repository is a modified version of it; `NOTICE` says whose work it builds on. `licenses/` holds the other notices, at the paths that the repository keeps them at.
