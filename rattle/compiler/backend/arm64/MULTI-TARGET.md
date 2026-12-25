# One compiler for x86-64 Linux and arm64 macOS

This branch began as an overlay: `over/` holds 257 files that replace upstream's, 51 more, and a list of 13 to leave
out, and `layer.py` lays them over upstream's tree. That makes a compiler for arm64 macOS only. The aim now is one
compiler that targets both, chosen when it builds, with each target's proofs. This is the plan for getting there.

## What upstream already has

- `BuildTarget` (`resolve/src/collect/options.rt`), with one value, `X64Linux`, and `#![targets(..)]` on crates.
- `ThisTarget`, an instance that every contract and goal takes, so a proof can't assume its target.
- `Target` (`logic/semantics/language/src/Target.antt`), a record of what a target is, with one value, `x86_64`.
- The verdict's `Host`: a target, limits and a table of system calls. `known_linux` and `known_macos` are two.
- `cfg(target_os = ..)` and `cfg(target_arch = ..)`, which parse, but hold only for `linux` and `x86_64`.

## The shape

- **A target is chosen once**, by `--target x86_64-linux` (the default) or `--target aarch64-macos`. It decides
  `cfg`, `ThisTarget`, the generator's encoder, the runtime, the link's output and the verdict's host.
- **What differs by target is a choice, not a replacement.** Where upstream's file and the overlay's differ, both
  stay, selected by the target: an `enum` dispatch in code, a `Target` or a system in the logic, `cfg` in std.
- **What only arm64 needs is added beside x86's**, in its own crates and libraries: the model, the encoder of A64,
  the runtime's routines for macOS, the Mach-O writer, the macOS tables and host.
- **Each target keeps its own proofs.** x86 keeps upstream's. arm64 keeps the ones in this folder. A crate that
  serves both is proved for both.

## Order

Each phase leaves both targets building and proved, as far as each was before it.

1. **The choice.** `BuildTarget::Arm64Macos`, `--target`, `cfg` keys from it, and a `Target` for arm64 macOS: 16 KiB
   pages, which the arm64 proofs have borrowed `x86_64`'s 4 KiB for until now. `ThisTarget` says which system too.
2. **The logic.** The prelude's calls and signatures come from the target's table, through `ThisTarget`, so both
   tables are in the stated logic. The macOS libraries stop replacing Linux's.
3. **The backend.** The assembler's encoder, the runtime's calls, the adapters, the link's stubs (x86's after
   2 GiB, none on arm64) and the CLI's writer (ELF, or Mach-O) each choose by target. The relocation fields are
   already a union of both.
4. **The standard library.** `os::linux` and `os::macos` side by side, chosen by `cfg`, and its proofs for each.
5. **The verdict.** Its host from the target: `linux_host` and `known_linux`, or `macos_host` and `known_macos`.
6. **The build.** One compiler binary that targets both, its proofs run for each target, and tests of each target's
   executables: arm64's here, x86's on a Linux machine.

`over/` shrinks as each area moves; when it is empty, `layer.py` goes.

## What turned up

- **The backend's proofs assume `x86_64`.** 237 places in them rewrite a program's target to `x86_64` and compute
  its layouts with that. The arm64 generator rests on the same proofs, so arm64's programs say `x86_64` too, and
  claim its 4 KiB pages, which macOS doesn't have: it maps and unmaps 16 KiB at a time. `aarch64_macos` is in the
  logic, laid out as `x86_64` is, with 16 KiB pages. Moving arm64 to it means stating those 237 for what a target
  lays out, not for `x86_64` itself. That goes with the process theorem, where pages matter.
- **So a system is apart from a target.** `ThisTarget` gets a system, Linux or macOS, beside its target, and the
  prelude takes a call's signature from that system's table. A processor and a system are two things anyway.
- **arm64's forms of an instruction go in an `Inst::A64` of their own.** The overlay had added codings to x86's
  `Coding` (`Quiet`, `Signs` and `Full`, for the flags that are read), a release store to `SyncOp` and `Inst::Far`.
  Given to x86 as they were, x86 would have had to prove each of them about its own bytes, at every place in its
  theory that splits on a coding. That is work for instructions that x86 never writes. Now `Inst::A64` holds them:
  `A64::Coded`, `A64::Store` and `A64::Far`. Its meaning is what arm64's proofs use. x86's encoder has no bytes for
  it (`missing`, which no proof can spell), so x86's theory rules it out in one clause where it splits on `Inst`, and
  its emitter's checks refuse it as they refuse `Push` and `Pop`. No `A64` exists when those checks run on arm64
  either: its encoder makes them from x86's instructions after planning.
- **Specs and proofs can't use `cfg`.** A spec names the functions that it covers, and a target's build leaves some
  out. So a crate's `specs/` and `proofs/` have a folder for each target beside what all share, `targets/NAME/`,
  and a build for a target reads only its own.

## Done

- **The choice, in the compiler.** `BuildTarget::Arm64Macos`, named `aarch64-macos`; `--target`; `cfg`'s `target_arch`,
  `target_os` and `target_vendor` from it. Crates that list `x86_64-linux` list `aarch64-macos` too, and a crate that
  lists none has both, since it assumes nothing of its target. The arm64 build is for `aarch64-macos` now, and the
  suite is the same.
- **The bootstrap.** The LLVM port's compiler predates `aarch64-macos`, so `port-macos/build-arm64.sh` gives it a
  copy of the tree whose crate roots list only x86-64 Linux. The compiler that it makes builds the native one from the
  tree itself, which builds itself the same, byte for byte.
- **The prelude, by system.** `logic/generated` takes a call's signature from `RattleSystem`, which each system has
  its own of (`logic/linux/system`, `logic/macos/system`). The compiler keeps both targets' stated logic, and checks a
  step's against its target's.
- **A tree for each target.** `layer.py` and `prove.py` take `TARGET`: arm64 macOS is `rattle/` with `over/`, and
  x86-64 Linux is `rattle/` as it is. With one compiler, all 208 crates of x86-64 Linux prove, from nothing. arm64's 168 of 213 do, now that a crate keeps each x86 crate that its logic imports (`prove.py`'s `uses`): before, arm64's `codegen` passed on results kept from earlier.
- **What a linked program holds is apart from Linux.** `codegen/common/linked` has what the objects have to hold, for any target, and `x64_linking` keeps x86's proof that a Linux process runs them. `entry_of` is in `object`, and `RattleSystem.Calls.calls` names the system's call table, which the objects' spec uses. So arm64's `codegen`, CLI and prover rest on no Linux theory, and prove from nothing. The macOS process theorem will stand beside `x64_linking`.

