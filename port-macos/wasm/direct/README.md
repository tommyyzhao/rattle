# Direct Wasm for two-word Rattle libraries

The direct compiler emits one import-free module. Each export accepts two
i64s and returns one i64. Use BigInt.asUintN(64, result) at the JS boundary.
The distribution also contains the existing general Rattle compiler running
as an ARM64 guest. The two compilation paths share no instruction emitter.

## Offline run

Use Node with BigInt, WebAssembly, child processes and WASI preview 1. The
proof run needs the six AnTT data files alongside rattle.mjs. Run from the
extracted archive root. Use a fresh output directory for each run.

```sh
sha256sum -c SHA256SUMS
node --test direct/test.mjs
node direct/lab.mjs --kit rattle.mjs --model direct/Model.antt --out first
node direct/checked.mjs rattle.mjs direct/Model.antt first/library.rt leaf_7 18446744073709551615 1
node direct/test-checked.mjs first direct/Model.antt rattle.mjs
```

The first lab command proves and executes the direct library and compares
all outputs with a BigInt evaluator and the compiled Rattle program with
JIT off and on. It requires a real compiler cache hit and positive JIT
instruction counts. The counters cover the whole process including I/O.
Times in one receipt are observations, unsuitable for a speedup claim.
Repeat with `--seed 291713` and a different output directory. The last
command rechecks the proof and requires three specific AnTT refusals.
Allow several minutes. A timeout, missing checker or incomplete verdict
fails the command. The model is pinned in checked.mjs. Use a trusted kit
and archive digest. SHA256SUMS alone cannot authenticate a distribution.

For a fast, **unchecked** run without compiler or proof data use
`node direct/lab.mjs --out quick`. Build a library with
`node direct/direct.mjs build quick/library.rt lib.wasm` or evaluate one
input with `node direct/direct.mjs run quick/library.rt leaf_7 2 3`.
The latter checks just the supplied input. The fast path requires only
direct.mjs, lab.mjs and corpus.mjs. No npm install is needed.

## Supported input and evidence

Use this exact spelling and LF layout for checked input. Separate
declarations with one blank line and terminate the file with one LF.

```rust
#[inline(never)]
pub fn mix(a: u64, b: u64) -> u64 { a.wrapping_mul(7).wrapping_sub(b) }

#[inline(never)]
pub fn larger(a: u64, b: u64) -> u64 { if a < b { b } else { a } }
```

The parser permits 1–256 distinct lowercase ASCII identifiers up to 63
characters, digits and underscores after the first letter, and at most
256 KiB of ASCII source. It reserves main and keywords. Bodies are a or b
with up to 16 wrapping_add, wrapping_sub or wrapping_mul calls on a, b or
a canonical decimal u64, the three bitwise expressions a & b, a | b,
a ^ b, or unsigned if x < y { l } else { r } with arguments for all four
positions. Comments, contracts, imports, calls, other types, memory,
effects, recursion and the main driver are outside this profile. The
unchecked parser tolerates additional whitespace. The direct compiler
does not perform general Rattle name resolution or type checking.
Large valid libraries may exceed checker limits, including the 1 MiB
proof input limit. No proof is returned in that case.

For each library AnTT checks the canonical declaration bytes against
IntegerFlags source spelling, then runs each emitted instruction stream
on symbolic arguments and compares the result with IntegerFlags.value.
A final equality checks the whole image against the type, functions,
ordered named exports, sizes, zero locals and those same bodies. The
generator splits source at blank lines and the proof checks each
declaration including its final LF. The image equality uses balanced
concatenation to limit stack depth. This is translation validation in
a local Wasm subset model. The proof assumes u64 inputs, the correspondence
of this model to Wasm, the checker and its native primitives, trusted
generation and linking of the obligations, and correct V8 execution.
There is no theorem for arbitrary Rattle programs, the general compiler,
the ARM64 VM, its host or JIT, or an x86 backend. A lab mismatch in the
direct path is replayed with bits cleared from the arguments and trip
count. VM mismatches retain the original seed and failing position.

## Repository reproduction

From port-macos/wasm after building the distribution and proof kit,
set D to the distribution directory and ANTT to a compatible native
checker. Python 3.10+ is needed for independent extraction and validation.

```sh
python3 direct/pack.py "$D/Model.antt"
node direct/lab.mjs --kit "$D/rattle.mjs" --model "$D/Model.antt" --out first
node direct/test-checked.mjs first "$D/Model.antt" "$D/rattle.mjs"
python3 direct/test_verify.py first
python3 direct/verify.py first/library.rt first/library.wasm --antt "$ANTT" --negative
```

The independent Python reader uses validate-leaves.py, verifies canonical
LEB, stack operations and section boundaries, and regenerates the exact
obligations. Omitting --antt runs structural checks only. The native
negative control requires the first function to return a. The portable
checker uses a flattened copy of the same repository definitions since
the Wasm kit ships std only. Review changes to those definitions before
updating the pin. Generate a small offline Vibe request with
`python3 direct/vibe.py > request.txt`. It omits compiler and proof assets.
