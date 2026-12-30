# Carry and borrow on Apple Silicon

The optimizer's [state relation](../../../performs/specs/Shown.antt) reads the
abstract carry flag as the complement of architectural C. For 64-bit register
arithmetic with all flags live, the [encoder](../../../over/compiler/backend/x86/encode/src/general.rt)
uses `ADDS` followed by `CFINV` for addition. Subtraction uses `SUBS` alone.
After subtraction, C already means that no borrow occurred.

Run `antt check --no-cache src` here. [Lib.antt](src/Lib.antt) checks the
decoding of three fixed instruction words with X0 and X1 as operands.
The project enables AnTT's native natural-number extension. The execution
statements quantify over the initial machine state and use
the low 64 bits of each input. They check the result and the N, Z, C and V
flags, including the sign rule for signed overflow. The carry inversion
preserves N, Z and V. The statements assume the ARM64 model and execute
the decoded instructions directly. Proving that the encoder emits these
words, that a process fetches them in order, and that the optimizer
selects the right flag mode are separate obligations.

On an Apple Silicon Mac, run the same words against widened integer
arithmetic. From this directory, run

```sh
clang -O2 -Wall -Wextra -Werror cpu.c -o /tmp/rattle-check-flags
/tmp/rattle-check-flags
```

The nine inputs include zero, both ends of the signed range and the
largest unsigned word. The check compares both operations over all 81
ordered pairs. For example, both 0 + 0 and 0 − 0 must leave NZCV equal
to 0110 after the full sequence. Leaving out `CFINV` gives 0100 for
the addition.

## Signed 32-bit immediates

[Immediate.antt](src/Immediate.antt) checks the two instruction sequences
observed in the rate parser. `SUB W9, W9, #48` and the pair
`MOVN W19, #47`, `ADD W9, W9, W19` give the same zero-extended
32-bit result for every input. The proof checks the three encodings,
flags, memory, stack pointer, vectors and register preservation. The
long sequence advances twice as far and overwrites X19. Its use requires
that register to be spare. Two fetch lemmas cover a continuation that
restores X19 from X20 with `ADD X19, X20, XZR`. The rejoin proof checks
both results including X19 and the four-byte PC adjustment. If the caller
saved X19 in X20 this also restores the incoming value. The tests replace
X20 with the live X19 and require the proof to fail. The theorem does
not cover register allocation or branches elsewhere in the parser.

## ARMv8 compatibility sequences

[Portable.antt](src/Portable.antt) checks the exact replacement words
used by [the Linux test runner](../../../tests/run-words.sh) when a CPU
lacks FlagM. One sequence reads NZCV into X16, toggles bit 29 and writes
NZCV back. The other inserts bit 0 of X22 there instead. For any starting
machine, `inverts` and `replaces` show that the four resulting flags match
CFINV and RMIF X22, #63, #2 respectively. The preservation lemmas cover
memory, SP, vectors and every general register except X16, and show that
the program counter advances by 12 bytes modulo 2^64.

These are instruction-level results. A substitution still requires X16
to be dead at the site and any affected relative references to be adjusted.
The runner applies them only to specific fixtures. No theorem here checks
the shell substitution, proves liveness, or transfers the whole-function
theorem to a modified binary.

For rotation zero, the C mask selects source bit 1. The additional
`replaces_one` lemma checks a four-word replacement using BFXIL and BFI.
It uses the same scratch register and advances the PC by 16 bytes.
Run `cc -O2 -Wall -Wextra -Werror portable.c -o portable && ./portable`
on Linux ARM64 or Apple Silicon. Add `-DCHECK_FLAGM` only on hardware
with FlagM to compare both sequences directly with RMIF. The 32,768
checks include all flag combinations and every low byte of the source.

## Fetch from the Linux baseline image

[Fetch.antt](src/Fetch.antt) decodes the replacement at the current PC and
fetches each successive instruction at the PC produced by execution.
`correct` proves the three-word effect, including the scratch exception.
`add_correct` also fetches the preceding `ADDS Xd, Xd, X17` for every
virtual destination X0 through X15. It proves the low 64 bits of the sum,
the abstract carry, equality of all flags with the FlagM sequence, PC
advance by 16 and preservation of memory. The input machine must contain
the four indicated words at the fetch addresses. The theorem assumes the
right operand is already in X17. It covers neither operand selection nor
execution that enters in the middle of the sequence.

The experimental Linux optimizer uses X16 for addresses. Its
`optimizer_flags` proof fetches the three distinct X29 words instead
and establishes the same flags, PC increment, memory, SP, vector and
register preservation with X29 as the only scratch exception. Liveness
of that register is an obligation of the allocator and encoder.

[Return.antt](src/Return.antt) fetches the optimized pop into X30 and
`RET`. For arbitrary incoming registers and bytes it shows where the PC
and X4 end up and compares that pair to the baseline pop and branch via
X16. The two modeled results agree up to X16 and X30. This assumes a
readable return slot and a valid destination for continued execution.

## Linked wrapping addition on Linux ARM64

[Linked.antt](src/Linked.antt) executes two complete function paths from
[witness.rt](../../../../../../../port-macos/linux-arm64/witness.rt).
[Image.antt](src/Image.antt) contains the linked addresses and words of
the caller and its callee. [Reference.antt](src/Reference.antt) contains
the corresponding ranges before sparse constants and direct transfers.
Reproduce both with [the native layer](../../../../../../../port-macos/linux-arm64/NATIVE.md),
using `witness.py --reference` for the reference executable. Use
`--emit NEW_FILE` to inspect a changed image before replacing any proof
input. Run `antt check --no-cache src` from this directory. To check
the original and reject changes to the arithmetic, spill address and
return address, run `python3 test-linked.py /path/to/antt`.

For arbitrary input words in X7 and X6, the two executions take 51 and
71 modeled instructions respectively. Both reach PC 0x4000 with the
sum modulo 2^64 in X0, X4 at 0x2008 and X5 restored. The checker fetches
and decodes each word at the current PC, checks predictability and
alignment, and requires SP = 0x3000 at every step. It rejects writes
outside [0x1f00, 0x2000) and permits reads only in that frame, the
return slot, or the reference call's four-byte displacement. Replacing
the optimized spill and reload F81D80A0 and F85D80A0 with F81000A0 and
F85000A0 still gives the right sum but fails the frame check.

The theorem `arbitrary_equivalent` allows arbitrary initial contents of
the frame and of general registers outside the specified inputs, stack
registers and guard. Both executions preserve SP, X15 and the syscall
gate in X28. The load base, stack layout, return address, guard, initial
flags and vectors are fixed by `entry`. The comparison does not equate
dead stack bytes or final scratch registers. The theorem assumes the A64 model, symbol extraction and the
stated calling convention. It excludes program startup, argument parsing,
I/O, the overflow path of the stack guard and other compiled functions.

## Whole-program O3

Run `compile-native.sh --release` with an optimizer kit on
`witness.rt`, and `python3 witness.py --release EXECUTABLE` from the
Linux port directory. The extractor checks the ELF layout, function
address, length and every word against [ReleaseImage.antt](src/ReleaseImage.antt).
There is no separate library function on this path. The inlined
`witness::add_words` at 0x205d0 is exactly ADD, MOV, LDR and RET.

In [Linked.antt](src/Linked.antt), `release_equivalent` relates the
four-step execution to the 71-step reference under the same ABI setup.
[Release.antt](src/Release.antt) also proves `correct` at any PC with
those four words. It needs no fixed return slot contents, input words,
scratch registers, flags or initial stack pointers. The result in X0 is
the sum of X7 and X6 modulo 2^64. The PC takes the word at X4 and X4
advances by eight. Memory, NZCV, SP, vectors and every general register
except X0, X4, X7 and X30 are preserved. The model assumes instruction
and data accesses succeed. The theorem does not prove caller behavior,
the kernel's mappings, or the optimizer for other code.

## Optimized subtraction, multiplication and comparison

Build `wordmath.rt` with the same kit and `--release`. Run
`python3 witness.py --wordmath EXECUTABLE` in the Linux port directory.
[WordImage.antt](src/WordImage.antt) contains all three function bodies.
The linked proofs use the same bounded instruction fetch, return slot
and observations as `release_result`. The two inputs are reduced to u64.
Subtraction and multiplication wrap modulo 2^64. CMP followed by CSEL
selects the greater unsigned operand, including ties. The tests in
`test-linked.py` change SUB to ADD, multiply the first operand by itself,
and reverse the selection condition. Each fault must break its own theorem.

## Linux ARMv8.0 optimizer flags

The optimizer can copy any bit of X19 to C, X22 bit 0 to C, and X21
bit 31 or 63 to V. Recreate the checked words on Linux ARM64 from
a staged `--optimizer` tree and a native kit. Run from this directory.

```sh
python3 ../../../../../../../port-macos/linux-arm64/emit-flags.py "$KIT" "$STAGED" > fresh.txt
cmp fresh.txt optimizer-flags.txt
python3 test-flags.py "$ANTT" fresh.txt
```

Without a second argument the test uses the committed encoder output.
It creates 67 declarations in a temporary copy of this project. Each
proof fetches the actual words, compares all four flags to RMIF with a
fixed rotation and mask, and checks PC, SP, memory, vectors and every
general register except X29. The checker must also reject an altered
BFXIL that takes bit 2 instead of bit 1. X19 is already complemented
by the time the replacement runs. This test covers the replacements
themselves, assuming reserved X29 and the model's instruction semantics.
