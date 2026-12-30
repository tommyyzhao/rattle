# ARM64 relative instruction traces

From this directory, run `antt check --no-cache src`. To inspect one statement and the definitions it depends on, run `antt print --standalone src/Lib.antt address_skips`.

[Lib.antt](src/Lib.antt) fixes representative words from [relative_words](../../../over/compiler/backend/x86/assembler/specs/Encoding.antt) for Jump, JumpIf Equal, LoadAddress Rax and Call. Each instruction is fetched from the modeled program counter, decoded, checked for predictability and executed by the ARM64 model. Each event checks the fetch address and the processor's description of its data access. Instruction fetch and literal reads share one byte map.

The first five proofs quantify over the displacement, stored as its low four bytes. The load of the displacement reads data. The address calculation steps over that data, the call pushes its return address onto the logical stack in X4, and an untaken conditional jump skips the entire tail. A distance can decode as a branch or even as a store that writes back to the architectural stack pointer. The proofs include both examples.

The single-template traces stop at the transfer. With displacement −4 a jump targets the literal itself. The adjacent-template examples take this one step further. Displacement 0 enters a second jump that reads its own displacement as data. Displacement 16 lands directly on that same aligned word and executes a store that changes SP. These are constructed byte maps. A linker or process proof must separately justify each destination as an allowed entry. The examples make no claim that a valid compiler output takes the second path.

[Alignment.antt](src/Alignment.antt) adds a premise to this test harness for runs with SP alignment checking enabled. A register-based memory operation using SP requires the incoming SP to be a multiple of 16. Scalar loads and stores using a base below 31 meet this premise for any SP. The test distinguishes SP from register 31 used for data or an index. A two-store trace shows why the premise must be checked again after writeback, even if the next effective address is aligned.

The trace accepts an instruction without an explicit alignment rule only when `Arm64.Execute.access_of` reports no data access. A new modeled read, write or update therefore needs a rule before it can pass a trace. The PC-relative literal read has an explicit exemption because it uses the program counter. Review the existing rules when changing an instruction's operands or memory behavior.

This premise leaves the compiler's `Chip.IsNext` and the trusted processor model unchanged. The checks fix the placement, initial registers, memory and templates. They do not establish a correspondence with every assembler output, a valid linked image, or a complete process run.

## Which address does a switch select?

In the adjacent example the first jump starts at `0x1000`, the second at `0x1014`, and the second displacement lies at `0x1024`. The [baseline switch generator](../../../over/compiler/backend/codegen/baseline/src/statement/cases.rt) multiplies the table index by 20. For this layout, index 1 therefore selects `0x1014`. Both addresses are four-byte aligned, so checking alignment alone would miss a jump to `0x1024`.

The [switch proof](../../../over/compiler/backend/codegen/baseline/refinement/lemmas/Control/Cases.antt) separates two steps. Given the table layout and an in-range index, `entry_at` identifies the jump at `from + 20 * entry`. Then `run_table` uses the `Arrives` premise for the selected case label to continue execution. The [assembler's `Binds` predicate](../../../over/compiler/backend/x86/assembler/specs/Assembler.antt) records the current address and consumes zero bytes. A label at the end of a fragment therefore needs a separate argument about what follows it.

## Direct branch after relocation

[Direct.antt](src/Direct.antt) checks the unconditional B used by the
experimental Linux baseline linker. For any aligned source and target
within the signed 28-bit byte range, it proves that the wrapping difference
and 26-bit encoding land on the target. The fetch theorem assumes that
encoded word is present at the architectural PC. Decoding and execution
then change just the PC, preserving memory and all other register state.
The template lemmas also compare the decoded operations of the old
jump and call with their direct replacements. They use the displacement
in the original byte map and require alignment and reachability from
the new branch PC. For calls, both sides push the same virtual return
address. The conclusion includes data memory, stack pointer, vectors,
NZCV and every general register except the two assembler temporaries.
This comparison executes instructions directly on the same data memory.
The linker must separately show which bytes are instructions, supply the
new instruction fetches, preserve the code during the push and justify
the intended destination.
