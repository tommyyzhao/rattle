# A macOS process, and what it does

On x86-64 Linux, upstream proves `IsCompiledFrom`: every fair run of an executable looks like a fair run of its
MIR. It rests on a trusted model of an x86 user process under Linux (`X86User`, in `x86-model/`), and on about
70,000 lines of proof that the runtime, start code and linked program follow it (`../refinement/linux`,
`../runtime/theory`). arm64 has the level below that: each function's code does what its MIR says
(`HasCodeOf`). This is the plan for the rest, on arm64 macOS.

## What can be shared

`X86User.Machine` separates what a system supplies from the processor. `Interface` (the types of requests,
replies, notices and acts) and `World` (the outside world as an automaton) name nothing of x86, and the model of
macOS uses them as they are. The user machine, its steps, the kernel's view of a thread's registers, and the
properties of runs (`Run`, fairness, `Defined`) are x86's, so macOS has its own of each, over `model/`'s state.

## What is trusted

- `model/`, the A64 instructions, as now.
- **New:** the process. One thread to start with (see below). Memory is a map from addresses to bytes, with
  the pages that are mapped and their rights.
- **New:** dyld, as far as our executables need it. It maps the Mach-O file's segments, fills the table of
  pointers that `link/macho.rt` asks for with the addresses of libSystem's functions, and starts the thread at
  `LC_MAIN` with Apple's arguments.
- **New:** libSystem, as a kernel in `Interface`'s sense: a call is a branch to one of those addresses, with
  arguments in the registers of Apple's convention. What each call does is its row in `logic/macos/calls`,
  which is already trusted, and the world answers it as `World` says.

Each of these is tested on this Mac, as `model/tests/compare.py` tests `model/`: programs that the compiler
writes are run, and what they do is compared with what the model says that they may do.

## The order

1. The model's statement: the user machine, its steps, libSystem's calls and dyld's loading, for one thread.
2. Its tests on this Mac.
3. `link/macho.rt` writes what that dyld loads (step 3b of the plan).
4. The runtime's routines do what their contracts name, on the model (step 3c), and the start code gives
   `Started` (3d).
5. The join (3e): `IsCompiledFrom` for macOS, `MeetsClaim` from it, and `IsBuiltFrom.meets` on arm64. Then
   `beside` and `inlined` say on each target what they build.

## Found on the way

- **A panic's report looked like a `write`.** The runtime sent a panic's message through the same function of
  libSystem as a program's own `write`, so a process couldn't show a `report` as MIR's trace does. It now sends it
  with `write$NOCANCEL`, which is `write` without the point where a thread may be cancelled, which Apple's headers
  name with `__DARWIN_NOCANCEL`, and which no program calls. It writes every byte, zeros too. The model shows it as
  MIR's `report`. `fwrite` to `stderr` would have had to read libSystem's memory, and `dprintf` stops at a zero.
- **Only a result's size is checked against Apple's headers.** `logic/macos/calls/tests/headers.py` checks that
  a result has 8 bytes if its row says `wide`, and 4 otherwise. That a `uid_t` is unsigned isn't checked.

## Done

- `process/src/Calls.antt`: a call of a row's function. What it reads of the registers, the stack and memory, as
  MIR's request; what the reply leaves in X0, `errno`, memory and the registers that Apple's convention keeps.
- `process/src/Process.antt`: one thread's steps, the runtime's own functions, and the `Snapshot` that it shows.
- `process/src/Loading.antt`: dyld's start of the files that `macho.rt` writes, and nothing else.
- `process/src/Runs.antt`: runs, fair ones, what a process reaches, and what is defined.
- `process/src/Theorem.antt`: `IsCompiledFrom` for macOS, as Linux's is stated.

So step 1 is done. Each of these is trusted, and assumes:

- A function of libSystem uses at most 16 KiB of the stack below SP (`frame_room_bound`).
- macOS accepts the file's signature, dyld keeps the image below 2^47, and the first stack has 64 KiB below SP.
- MIR's layouts are x86-64's (`../MULTI-TARGET.md`).

Step 2 tests what can be tested of these on this Mac: the registers that each function keeps, how much stack
each uses, and that the loader's reading of our files is what dyld does with them.

- `process/tests/frames/run.sh` calls each function that a program may call, and the runtime's own but `_exit` and
  the threads', with arguments that do real work, on a stack of its own. Each kept X19 to X28 and D8 to D15, and
  none changed its arguments on the stack, which Apple's convention would allow and the model says doesn't happen.
  The deepest went 5,416 bytes below SP (`fcopyfile`), a third of `frame_room_bound`. That shows the bound for
  these calls, not for all that a function may do.
- `process/tests/start/check.py FILE` reads an executable as `executable_of` does, starts it under lldb with ASLR
  on, and checks the process at its entry against `Starts`: the slide, each segment's place, rights and bytes,
  nothing of the process's below the image, each slot's function, X0 to X2, SP, the 64 KiB below it, and X30. All
  248 checks pass for a program that returns 0. The reading of the file is a copy in Python of the AnTT, checked
  against it only by reading: AnTT can't evaluate the parser over a file of 200 KB.
- `process/tests/answers/run.sh` checks what a reply leaves: -1 in X0 as wide as C's result, with the error in
  `errno`, on a failure; a buffer written no further than what it received, and nothing around it. Seven cases
  pass, of `read`, `close`, `fstat` and `getsockname`.

## Step 3: the file

The linker is proved to write an ELF file of three segments. `cli/src/mac.rt` makes a Mach-O file of them with
`mac/macho.rt`, and both were `unproved` in the CLI's crate; neither is now. What they have to show: for an ELF laid out as the
linker's contract says, `executable_of` reads the Mach-O file as the same three segments, each with its bytes at
the same distance from the base, then the table's segment, one bind for each slot of the table, naming `_` and
its import, and the entry a page past the base. With `Starts.places` that gives `loading/specs/Image`'s `Image`,
whose `ram` is the process's memory, for the join.

1. `macho_file image`, in AnTT: the file that `write` builds, as lists end to end.
2. Contracts on `macho.rt`'s helpers, so that `write` ensures that it gives `macho_file image`, and `mac-macho`
   leaves the CLI's `unproved` list. The signature's bytes need nothing proved: the model reads only its length.
3. A lemma that `executable_of (macho_file image)` is that executable, from lemmas that read little-endian numbers
   out of lists end to end.
4. The same for `mac.rt`'s `executable`, from the ELF to the image.

Done of it: 1 and 2. `macho/` is the crate `arm64_macho`, which only allocates and never panics, and whose `write`
is proved to return `specs.file_of`, byte for byte, but for the UUID's 16 bytes and what follows where the
signature starts. A segment, the table's chain, the fixups and every command are each stated in `macho/specs`, and
each helper is proved to write its own (`macho/proofs`).

3 is done too, in `macho/reads`, the crate `arm64_macho_reads`, which only arm64 builds since it reads the file
with `Arm64Process`. Its `loads` says that `executable_of` of `file_of`, with no other library, is the seven
segments from the header at 2^32, the entry 16 KiB past the header plus the image's, and each import bound to its
slot of the table, 8 bytes apart, by C's name for it. It takes what `write` promises when it succeeds, and
`write` now promises all that it checks: each segment's bytes fit its memory, the file and the memory end in 64
bits, the headers' 32-bit fields hold their numbers, there is at least one import and at most 2048, with no
library there is no other library's import, and each import's name `names_fit`.

Proving it found two things that `write` didn't check, which it now does. `__LINKEDIT`'s memory could end past
2^64 from the base, and a name could have a zero byte, so that dyld would bind the wrong name. A name with a zero
now makes `write` fail, and so does one of 4095 bytes or more, which is a limit of the model of dyld, not of dyld.

4 is done as far as `mac.rt` goes. `write`'s promise is now `specs.Writes`, over plain lists and numbers, and
`writes-loads` takes it to what dyld reads. `mac.rt`'s `executable` calls `made_of`, which reads the ELF with
`arm64_macho`'s reads and promises that its file is `Writes` of the three `PT_LOAD` segments' bytes, sizes and the
entry. `linker-loads` says that a file with `link`'s headers at its start has the entry and the three segments of
its layout, each at its address in the file.

`link` now also promises `LaidOut` (`specs/Shape.antt`): its layout, each section's contents, its headers at 0 and
the body at 16384, which name nothing of Linux.

From those, `elf-memory` (`macho/reads/lemmas/Image.antt`) reads the image in a process that dyld starts of
`made_of`'s file. Each of the linker's addresses up to the image's end, 16 KiB past the header at 2^32 and the
slide, holds the linker's byte there below the zeros, and zero past them. That is the macOS side of what Linux's
`MapsBody` gives `link`'s `has_program`.

`link`'s `HasProgram` is now `HasImage`, over how a system holds bytes, and the entry's registers; `has_image` is its
proof over `MapsImage`. `mac-image` (`macho/reads/lemmas/Maps.antt`) is `HasImage` for macOS: in a process that dyld
starts of `made_of`'s file, the linker's program with each byte and its page's rights, 16 KiB past the header, by
`link`'s own proof. `elf-entry` gives the entry. On the way, `mac.rt` now refuses an ELF whose loads ask for more
than a page's alignment, which dyld wouldn't have kept.

What the join still needs of this step:

- The CLI writes the ELF to disk, as it streams a large link, and reads it back before `made_of`. The join takes
  the file system to give back what was written, which upstream's claim also trusts when it writes the executable.
- `runtime::MACOS_IMPORTS` is tied to `Macos.imports` only by `table.py`'s test. A constant that is a slice of
  strings doesn't reach AnTT (numbers like `macos-EXIT_SLOT` do), so no lemma can read it. It needs a function
  that builds the list, with a contract that it is `Macos.imports`.

From the review of this step (roscopeco/rattle#1):

- Programs with foreign code are outside the end-to-end theorem. `writes-loads` covers no other library, and the
  model takes one `LC_LOAD_DYLIB` and binds only libSystem's ordinal. Covering them changes the trusted model.
- The model accepted some files that dyld refuses. It now checks that the commands fit in the file and `__TEXT`,
  that a library's path ends inside its command, and that the fixups lie in the file with what they point to inside
  their size. It still doesn't read segments' names, which needs a field that `Segment` hasn't.

## Step 3c: the runtime

The runtime is written in the baseline generator's assembler, whose instructions are the abstract machine of
`../x86/assembler/specs/Machine.antt`; on arm64 each is a few words of A64 that an arm64 processor is proved to
follow. `../runtime/theory`'s proofs (51 lemma files, 16,000 lines) are mostly about that machine: its most used
modules are the assembler's `Machine`, `Follows`, `Loaded` and `Assembler`. 24 of its files name x86 or Linux: the
x86 chip that follows the machine (`assembler_theory`'s `Chip`), Linux's `execve` and ELF loading, and Linux's
settings, clock and call operands.

But the runtime for macOS (`over/compiler/backend/runtime`) isn't Linux's with other calls. Its routines are its
own: each request is `macos::call`, a few raw A64 words (save, the arguments, `blr` through the table's slot, the
answer, restore) that aren't the machine's instructions, and some of Linux's work, such as advice on huge pages, is
gone. `runtime_theory`'s `IsLinux` is parametric in the chip and the kernel, but its routines' proofs are about
Linux's routines. So:

1. **A request.** A lemma that `call`'s words, run by the A64 model in a process of `process/src`, are the call of
   the slot's row (`Calls.antt`), with the arguments from the registers that the runtime's convention names, and
   leave the answer and the registers as `call`'s contract says. Every routine's proof uses it at each request.
2. **The routines.** Each of macOS's routines, from its words, over the machine where it is the machine's
   instructions (the encoder's A64 is proved to follow them) and with 1 at each request, does what the theorem about
   a process needs. `runtime_theory`'s lemmas about memory and the machine that name no system are shared, after
   they are split out of it, which x86's 209 of 209 checks.
3. **The start.** The routines that run before `main`, from what `Starts` gives, to `Started`.

Done of it, in `hosted/` (the crate `arm64_hosted`):

- The bridge (`lemmas/Steps.antt`): where a process holds an image's code and its pages let the thread do what the
  chip's rights let it (`Agrees`), the chip's runs over the image are the process's runs (`bridge`), over all 20
  kinds of step; `set_bytes-outside` (`lemmas/Bridge.antt`) shows each instruction of the model writes only its
  own bytes. `own-call` is a call of one of the runtime's own functions, as a step.
- Found on the way: the model of A64 has no `stp`, no `ldp` and no `add` or `sub` of SP, and the runtime's calls
  to libSystem used them, so each would have been undefined in the model. They are now single loads and stores
  (`over/compiler/backend/runtime/src/macos.rt`), checked against clang and on a program, and the suite and the
  native compiler's fixed point are as before.
- Of a request (1), for a host whose answer has no words (`Kind::Ignored`): done, as `ignored-call`
  (`lemmas/Host.antt`). From a process where the chip stands for the caller's core at the call's first word, the
  call's words run, as the process's steps, to the call of the slot's row, and then to a process that agrees again,
  where the chip stands for `returned`, the shape of `runtime_theory`'s `resume`: the result in `rax`; `rcx`, `r11`,
  the vectors, the flags and memory as they come out; every other register the caller's; SP as it was. Or the pipe
  breaks, or the world kills the process. Its pieces:
  - on the chip (`lemmas/Calling.antt`): the save (`save-runs`), the moves of the arguments (`arguments-runs`),
    `LoadAddress` step by step (`load-address-exact`, `load-address-stands`), the slot's load and `blr`
    (`slot-call-runs`), joined in `request-runs`; the restore (`restore-runs`, `restored-stands`). Each names its state,
    so SP and X30 are known by computation (`request-sp`, `request-x30`).
  - in the process (`lemmas/Request.antt`, `lemmas/Steps.antt`): the request arrives where PC is the function that the
    table's slot holds (`request-arrives`), by the bridge, which keeps all but registers and memory (`bridge-keeps`);
    then libSystem's two steps (`system-call`), all 17 of the model's other steps ruled out.
  - after the answer (`lemmas/Answer.antt`): the process agrees again (`answered-agrees`): the image's bytes are on
    pages the thread can't write and apart from `errno` (`Agrees.fixed`), so outside the frame and every buffer
    (`filled-outside`); and the save's slots are as they were, apart from `errno` (`Agrees.errno_apart`) and missed by
    every buffer (`filled-misses`).
- Found on the way: `call_slot` found the table with `adrp`, whose page is known only at link time, so its decoding
  would have been a proof of its own. It now uses the machine's `LoadAddress` into R11, which a call may change.
- **Assumed**, in the model: memory holds bytes where it comes from outside, at the start and after a call
  (`Starts.holds_bytes`, `ReturnsFrom`, `Answers.are_bytes`).
- The slot's word decodes by `refl` where the slot is a number, as at each call site; over a variable slot `grind_qf`
  runs out of steps, so the lemmas take it as `IsSlotLoad`.

Since then, also done in `lemmas/Host.antt`: the call for any callee, `call-runs`, which takes the callee's part as a
hypothesis (it returns with SP and the save's bytes kept, or it ends); the callee as one of libSystem's rows
(`row-callee`, the shape the routines need) and as one of the runtime's own functions (`own-callee`, the shape
`macos::call` needs, as its 14 hosts bind to `Own` functions); and the answers `no-answer`, `status-answer`,
`wide-answer` and `narrow-answer`. Wide's failure path calls `__error` (`error-call`) and reads errno in the process
(`errno-read`).

Found and fixed in the model: errno is on a page of the system's (dyld's `__DATA_DIRTY` for the first thread, `rw-`),
and the system's pages were no page of the thread's, so the runtime's read of errno would have been undefined. A read
within errno's four bytes is now allowed (`reads_errno`, `may_reach`).

Next of 1: for each own function, the step that classifies its `OwnStep`s for `own-callee` (`map` and `unmap` change
pages, so `Agrees` after them needs its own lemma); each row's reading from the argument registers; and, for the join,
`Agrees` at the start from `Starts` (`fixed`, `errno_apart`, errno an address apart from the frame), and that the
table's slots keep dyld's binds.

Then the join (3e) puts `mac-image`, `elf-entry` and these together into `IsCompiledFrom` for macOS.

## Threads

`../refinement/threads` proves the program from its functions on a machine with store buffers, which is x86's
order. arm64's is weaker. So the first theorem is for programs with one thread: the model has one, and a
program that spawns isn't covered. Threads need either a proof that the code that the compiler writes keeps
x86's order where it matters, or a theorem for arm64's own order. That is step 5, and it needs a choice that
costs speed or proof; it comes with a comparison of the two.
