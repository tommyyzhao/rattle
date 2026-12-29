# ARM64 relative instruction traces

From this directory, run `antt check --no-cache src`. To inspect one statement and the definitions it depends on, run `antt print --standalone src/Lib.antt address_skips`.

[Lib.antt](src/Lib.antt) fixes representative words from [relative_words](../../../over/compiler/backend/x86/assembler/specs/Encoding.antt) for Jump, JumpIf Equal, LoadAddress Rax and Call. Each instruction is fetched from the modeled program counter, decoded, checked for predictability and executed by the ARM64 model. Each event checks the fetch address and the processor's description of its data access. Instruction fetch and literal reads share one byte map.

The first five proofs quantify over the displacement, stored as its low four bytes. The load of the displacement reads data. The address calculation steps over that data, the call pushes its return address onto the logical stack in X4, and an untaken conditional jump skips the entire tail. A distance can decode as a branch or even as a store that writes back to the architectural stack pointer. The proofs include both examples.

The trace stops at the transfer. With displacement −4 a jump targets the literal itself. A linker or process proof must separately show that the next address is an instruction boundary. These tests fix the placement, initial registers, memory and templates. They do not establish a correspondence with every assembler output, a valid linked image, or a complete process run.
