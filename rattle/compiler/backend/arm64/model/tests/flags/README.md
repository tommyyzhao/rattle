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
