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

[Wide.antt](src/Wide.antt) connects the packed OR expressions for MOVZ
and MOVK to decoding, and composes one MOVZ and three MOVKs for every
destination X0–X30 and every four 16-bit values. The result is the
assembled 64-bit word. The sequence preserves NZCV and other general
registers. `same_result` shows that omitting zero MOVKs above an initial
low MOVZ leaves the same destination. Its premises ensure the skipped
lanes already hold zero. The initial choice of lane and fill is handled separately.

[Sparse.antt](src/Sparse.antt) models the move-wide branch of
`Words::constant`. For every 64-bit input and X0–X30, `correct` extracts
the four halfwords, counts zero and all-one lanes, and chooses MOVZ or
MOVN. It runs the packed instruction words through the decoder and
execution model and reads back the input. The proof includes an initial
seed in any lane, skipped MOVKs and the all-fill case. The sequence
preserves the other general registers, NZCV, stack pointer, vectors and
memory. The PC advances by four bytes per emitted instruction, modulo
2^64. The length is one to four instructions and minimal among the two
fills. This does not establish minimality against other instruction
classes or cover the separate logical-immediate branch.

[Pool.antt](src/Pool.antt) checks the arithmetic behind the
[layout pass](../../../over/compiler/backend/codegen/optimizing/x86/assemble/src/places.rt)
and the [relocator](../../../over/compiler/backend/codegen/optimizing/emit/src/relocate.rt).
The aligned start of the constants is 16 bytes past the address used
in the code. The upper-pass lemma assumes that the final span from a
short reference to the end is at least eight bytes smaller than the
all-long span. It allows the alignment padding to change.

The `small_items` lemma bounds the pool displacement when the encoder
omits its mask for at most 4,096 items. The `writer_room` lemma shows
that reserving the relaxed length plus 252 bytes leaves room for a
63-word write at any cursor up to that length. Both bounds are conditional
on the stated item lengths and cursor bounds.

These statements leave the implementation's choice of instructions,
the span premise, and the connection between emitted bytes and a
loaded program to be proved. Run [constants.sh](../../../tests/constants.sh)
on Apple Silicon to exercise the encoder, layout and relocator together.
