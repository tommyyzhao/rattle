// SPDX-License-Identifier: Apache-2.0
// Replay the two-module workload developed in Vibe Work. Put this test
// beside rattle.mjs and the five data modules, then run node --test test-collatz.mts.
import {strict as assert} from 'node:assert';
import {createHash} from 'node:crypto';
import test from 'node:test';
import {CompileError,createWorker} from './rattle.mjs';

const main = `mod math;
#[unconfined]
fn main() {
    let mut args = std::env::try_args().unwrap();
    args.next();
    let n: u64 = args.next().unwrap().parse().unwrap();
    println!("{}", math::collatz_steps(n));
}
`;
const original = `pub fn collatz_steps(mut n: u64) -> u64 {
    let mut steps = 0u64;
    while n != 1u64 {
        if n % 2u64 == 0u64 {
            n = n / 2u64;
        } else {
            n = 3u64 * n + 1u64;
        }
        steps = steps + 1u64;
    }
    steps
}
`;
const edited = original
  .replace('n = 3u64 * n + 1u64;', 'n = n.wrapping_add(n.wrapping_add(n)).wrapping_add(1u64);')
  .replace('steps = steps + 1u64;', 'steps = steps.wrapping_add(1u64);');
const broken = edited.replace('let mut steps = 0u64;', 'let mut steps: u64 = true;');

// Match Vibe's generator. Zero never terminates, so exclude it from both sets.
const inputs: bigint[] = [1n,2n,3n,4n,5n,6n,7n,8n,9n,10n,27n,97n,703n,1024n,65535n,4294967295n];
let state = 0x9e3779b97f4a7c15n;
for (let i=0; i<12; i++) {
  state = BigInt.asUintN(64,state*6364136223846793005n + 1442695040888963407n);
  inputs.push((state >> 32n) % 4294967295n + 1n);
}

// Fold the guaranteed even step into the odd step. Check that each tested
// trajectory stays within the common domain of checked and wrapping u64.
function expected(n: bigint): number {
  let steps = 0;
  while (n !== 1n) {
    assert(steps < 10_000, 'reference did not converge');
    if (n & 1n) {
      n = n*3n + 1n;
      assert(n < 2n**64n, 'reference overflow');
      steps++;
    }
    n >>= 1n;
    steps++;
  }
  return steps;
}

test('Collatz across edits, a type error, rollback and a cache hit', async t=>{
  const worker = createWorker();
  t.after(()=>worker.close());
  const compile = (math: string) => worker.compile('main.rt',{'main.rt':main,'math.rt':math});
  async function verify(label: string, math: string) {
    const {wasm,timings} = await compile(math);
    assert.equal(timings.restored,label !== 'cold');
    const sha256 = createHash('sha256').update(wasm).digest('hex');
    for (const input of inputs) {
      const output = await worker.run(wasm,{args:[String(input)],timeout:10_000});
      assert.equal(output.code,0);
      assert.equal(output.stderr.length,0);
      assert.equal(new TextDecoder().decode(output.stdout),expected(input)+'\n',String(input));
    }
    t.diagnostic(JSON.stringify({label,bytes:wasm.length,sha256,timings,runs:inputs.length}));
    return wasm;
  }
  const cold = await verify('cold',original);
  const changed = await verify('edit',edited);
  assert.notDeepEqual(changed,cold);
  await assert.rejects(compile(broken),(error: unknown)=>{
    assert(error instanceof CompileError);
    assert.equal(error.stage,'object');
    assert.equal(error.code,1);
    const diagnostic = error.diagnostics[0];
    assert.equal(diagnostic.file,'math.rt');
    assert.equal(diagnostic.line,2);
    assert.equal(diagnostic.column,26);
    assert.match(diagnostic.message,/expected `u64`, found `bool`/);
    return true;
  });
  const corrected = await verify('corrected',original);
  assert.deepEqual(corrected,cold);
  const cached = await compile(original);
  assert.equal(cached.timings.cached,true);
  assert.deepEqual(cached.wasm,cold);
});
