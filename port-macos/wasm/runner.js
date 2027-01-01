// SPDX-License-Identifier: Apache-2.0
// bundle.py supplies sources, leaves and reference. No host imports or filesystem needed.
function requireThat(ok, message) {
  if (!ok) throw new Error(message);
}
const versions = typeof process === "object" && process.versions;
console.log(JSON.stringify({node: versions?.node, v8: versions?.v8,
  wasm: typeof WebAssembly, bigint: typeof BigInt, sources}));
requireThat(typeof WebAssembly === "object" && typeof BigInt === "function" &&
  typeof BigInt.asUintN === "function", "WebAssembly and BigInt required");

// Consume only the native extractor's prefix terms. select takes t, f, condition.
function lower(term) {
  const tokens = term.match(/[()]|[^()\s]+/g) || [];
  let pos = 0;
  function emit() {
    const token = tokens[pos++];
    if (token === "first") return [0x20, 0];
    if (token === "second") return [0x20, 1];
    requireThat(token === "(", "bad operand in " + term);
    const op = tokens[pos++];
    const x = emit(), y = emit();
    let code;
    if (op === "choose") {
      code = [...emit(), ...emit(), ...x, ...y, 0x54, 0x1b]; // i64.lt_u, select
    } else {
      const opcode = {plus: 0x7c, minus: 0x7d, times: 0x7e}[op];
      requireThat(Number.isInteger(opcode), "unsupported operation " + op);
      code = [...x, ...y, opcode];
    }
    requireThat(tokens[pos++] === ")", "bad arity in " + term);
    return code;
  }
  const code = emit();
  requireThat(pos === tokens.length, "trailing tokens in " + term);
  return code;
}

function sized(bytes) {
  const length = [];
  let n = bytes.length;
  while (n >= 128) {
    length.push(128 | (n & 127));
    n >>>= 7;
  }
  return [...length, n, ...bytes];
}

// Fixed fixture names are ASCII. Counts and function indices fit one byte.
function moduleBytes(entries) {
  const count = entries.length;
  const exports = entries.flatMap(([name], i) =>
    [...sized([...name].map(c => c.charCodeAt(0))), 0, i]);
  const bodies = entries.flatMap(([, term]) => sized([0, ...lower(term), 0x0b]));
  return Uint8Array.from([
    0, 97, 115, 109, 1, 0, 0, 0,
    1, ...sized([1, 0x60, 2, 0x7e, 0x7e, 1, 0x7e]),
    3, ...sized([count, ...Array(count).fill(0)]),
    7, ...sized([count, ...exports]),
    10, ...sized([count, ...bodies]),
  ]);
}

function instantiate(bytes) {
  requireThat(WebAssembly.validate(bytes), "invalid module");
  const mod = new WebAssembly.Module(bytes);
  requireThat(WebAssembly.Module.imports(mod).length === 0, "unexpected imports");
  return new WebAssembly.Instance(mod).exports;
}

// Independent formulas from the eight ensures clauses, with unsigned inputs.
const expected = {
  add_words: (a,b) => a+b,
  difference: (a,b) => a-b,
  product: (a,b) => a*b,
  larger: (a,b) => a > b ? a : b,
  double_plus: (a,b) => 2n*a+b,
  undo: a => a,
  next_product: (a,b) => a*(b+1n),
  minimum: (a,b) => a <= b ? a : b,
};
const names = Object.keys(expected);
requireThat(names.length === Object.keys(leaves).length &&
  names.every(name => typeof leaves[name] === "string"), "fixture set changed");
const word = x => BigInt.asUintN(64, x);
const sign = 1n << 63n;
const edges = [0n, 1n, 2n, (1n<<32n)-1n, 1n<<32n, sign-1n, sign, sign+1n, word(-2n), word(-1n)];
const pairs = edges.flatMap(a => edges.map(b => [a,b]));
const seed = 0x524154544c45n;
let state = seed;
function randomWord() {
  state ^= word(state << 13n);
  state ^= state >> 7n;
  state ^= word(state << 17n);
  return state;
}
for (let i = 0; i < 1024; i++) pairs.push([randomWord(), randomWord()]);

function mismatch(exports) {
  for (const name of names) {
    for (const [a,b] of pairs) {
      const actual = word(exports[name](a,b));
      const want = word(expected[name](a,b));
      if (actual !== want) return {name, a:String(a), b:String(b), actual:String(actual), want:String(want)};
    }
  }
  return null;
}

const bytes = moduleBytes([...names.slice(1), names[0]].map(name => [name, leaves[name]]));
// Bind the actual V8 input to the exact image in formal/Wasm.lean.
requireThat(bytes.length === reference.length && bytes.every((b,i) => b === reference[i]),
  "emitted module differs from the formal model");
const failure = mismatch(instantiate(bytes));
requireThat(!failure, JSON.stringify(failure));

// The last function is add_words. Change its final add to sub in the code section.
const wrong = bytes.slice();
const index = wrong.length - 2; // just before end
requireThat(wrong[index] === 0x7c, "missing add mutation site");
wrong[index] = 0x7d;
const caught = mismatch(instantiate(wrong));
requireThat(caught?.name === "add_words", "wrong module escaped detection");
console.log(JSON.stringify({bytes: bytes.length, imports: 0, names, seed: String(seed),
  boundaryPairs: edges.length ** 2, seededPairs: 1024, checks: pairs.length * names.length,
  validMutationCaught: caught}));
