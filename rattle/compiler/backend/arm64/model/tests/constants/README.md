# ARM64 constants

Run `antt check --no-cache src` here. This project uses the native
natural-number extension and the repository's trusted ARM64 model.

[MoveNot.antt](src/MoveNot.antt) decodes the two W0 instructions for
`0xFFFF1234` and `0x1234FFFF`. The general theorems `low_constant` and
`high_constant` start with the bitwise expression used by
[`Words::constant`](../../../over/compiler/backend/x86/encode/src/words.rt).
For any initial machine, register X0–X30 and 16-bit halfword, the model
decodes the word and executes it. The full 64-bit destination equals the
requested value, including clearing the upper 32 bits.

[Pool.antt](src/Pool.antt) checks the arithmetic behind the
[layout pass](../../../over/compiler/backend/codegen/optimizing/x86/assemble/src/places.rt)
and the [relocator](../../../over/compiler/backend/codegen/optimizing/emit/src/relocate.rt).
The aligned start of the constants is 16 bytes past the address used
in the code. The upper-pass lemma assumes that the final span from a
short reference to the end is at least eight bytes smaller than the
all-long span. It allows the alignment padding to change.

These statements leave the implementation's choice of instructions,
the span premise, and the connection between emitted bytes and a
loaded program to be proved. Run [constants.sh](../../../tests/constants.sh)
on Apple Silicon to exercise the encoder, layout and relocator together.
