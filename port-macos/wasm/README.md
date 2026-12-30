# Rattle u64 leaves on V8

Run `node port-macos/wasm/pilot.js` or supply that single generated script as
one Vibe input. No packages, file reads, WASI or network. The first JSON line
reports runtime capabilities and source SHA-256 digests. Require the second
line with 8,992 checks and a caught valid mutation, and a successful exit.
The host must support modern JS (including BigInt literals), synchronous
Wasm compilation and i64/BigInt calls. Vibe itself remains untested.

Regenerate from the repository root with the integrated native extractor.

```sh
d=$(mktemp -d)
python3 port-macos/wasm/bundle.py > "$d/pilot.js"
cmp "$d/pilot.js" port-macos/wasm/pilot.js && node "$d/pilot.js"
```

The native validator extracts the pure prefix of each source. Only the eight named
two-u64 leaves have independent contract formulas. The extractor accepts
a or b, up to 16 wrapping add/sub/mul steps with a or b, or unsigned
less-than selecting between arguments. The script lowers these terms to
one core Wasm module. It ignores main, I/O and proof text. No other types,
arbitrary calls, checked arithmetic, loops, memory or general Rattle parsing.

Workpool rattle-wasm-1035b7-v1 on moto exited 0 on Node 24.24.0,
V8 13.6.233.17-node.66. All eight exports passed 100 boundary pairs and
1,024 xorshift64 pairs each (seed 90440541162565). The 207-byte module
had zero imports. Changing add to sub still validated and instantiated,
then returned 18446744073709551615 for (0,1) instead of 1.
These are sampled checks only. No Wasm proof, AnTT run or self-hosting.
