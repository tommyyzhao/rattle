# Optimizer instruction proofs

[Integers.antt](lemmas/Integers.antt) relates seven single-word cases to
the abstract [instruction semantics](../../x86/inst/specs/Exec.antt).
All use `Keeps.Quiet`. The abstract result leaves no flag available to a
later instruction.

| Abstract 64-bit register operation | A64 word form |
|---|---|
| Move Xn to Xd | ORR Xd, XZR, Xn |
| Add to Xd | ADD Xd, Xd, Xn |
| Subtract from Xd | SUB Xd, Xd, Xn |
| Bitwise AND | AND Xd, Xd, Xn |
| Bitwise OR | ORR Xd, Xd, Xn |
| Bitwise XOR | EOR Xd, Xd, Xn |
| XOR Xd with itself | MOVZ Xd, #0 |

The arithmetic and bitwise proofs use operands in X0–X15. Each proof
assumes [Lies](lemmas/Stepping.antt), including an aligned word in the
image with the specified decoding, predictability and room to advance
the program counter. Given a related starting state and a successful
abstract step, [From](specs/Shown.antt) requires a permitted processor
step and a matching result for every such step. [Decoding.antt](../theory/lemmas/Decoding.antt)
checks word templates. Proving that the optimizer selects and places
these words remains separate work.

## Flags and fused forms

The shared semantics also describe the flag information for narrow
comparisons and tests (`Order`), product overflow recoded as a zero flag
(`Fits`), and bare floating comparisons (`Lean`). The floating comparison
uses V for unordered, N for less and Z for equal. Non-comparison lean
operations leave no flags available. These definitions specify the
intended behavior. The table above proves no flagged or context-dependent
optimization. The [full-flag arithmetic checks](../model/tests/flags/README.md)
exercise the processor model separately.

There is no abstract step for `A64.From`, `A64.Via` or `A64.Joined` yet.
[Valid](../../x86/inst/specs/Valid.antt) rejects all three. The executable
compiler can still emit them. A theorem conditional on a successful
abstract step gives no execution guarantee for these forms.

## Recheck on Apple Silicon

Use a native compiler built with the checkout's logic. From the repository
root, with `RATTLE` set to its absolute path, run

```sh
set -e
export RATTLE
export OUT="$(mktemp -d)"
export RATTLE_JOBS=2 RATTLE_PROOF_THREADS=3
driver=rattle/compiler/backend/arm64/prove.py
python3 "$driver" logic
python3 "$driver" iface arm64_performs
python3 "$driver" contracts arm64_performs
python3 "$driver" theorem x64 x64_theory arm64_theory arm64_performs
```

The contracts step checks the AnTT lemmas in the dependency closure.
The final command checks the four named crates, including library typing.
Keep the logs you need before removing the temporary output directory.
