// SPDX-License-Identifier: Apache-2.0
import {strict as assert} from 'node:assert';
import {createHash} from 'node:crypto';
import {createCompiler,doctor,runProgram} from './api.mjs';
import {CompileError} from './compiler.mjs';
import {sample} from './.build/embedded.mjs';

// Keep this check runnable in a fresh cloud directory with just the six
// JavaScript files. Neither Python nor a compiler on the host is required.
function selfTest() {
  const environment = doctor();
  const build = createCompiler();
  const start = performance.now();
  const root = 'main.rt';
  const first = build(root,{[root]:sample});
  const cases = [0,1,2,5,10,50,92,93,94,100,256,1000];
  const counts = {runs:0,diagnostics:0};
  for (const n of cases) {
    let a = 0n, b = 1n;
    for (let i=0;i<=n;i++) [a,b] = [b,a+b];
    const expected = BigInt.asUintN(64,a-1n);
    const result = runProgram(first.wasm,{args:[String(n)]});
    assert.equal(result.code,0);
    assert.equal(result.stdout.toString(),'sum('+n+') = '+expected+'\n');
    assert.equal(result.stderr.length,0);
    counts.runs++;
  }
  const repeated = build(root,{[root]:sample});
  assert(repeated.timings.cached);
  assert.deepEqual(repeated.wasm,first.wasm);
  const sources = {[root]:'mod math; fn main() { println!("{}", math::answer()); }',
    'math.rt':'pub fn answer() -> u64 { false }'};
  assert.throws(()=>build(root,sources),error=>{
    if (!(error instanceof CompileError) || error.diagnostics[0]?.file !== 'math.rt' ||
        !error.message.includes('found `bool`')) return false;
    counts.diagnostics++;
    return true;
  });
  sources['math.rt'] = 'pub fn answer() -> u64 { 6 * 7 }';
  const edit = build(root,sources);
  assert(edit.timings.restored);
  const changed = runProgram(edit.wasm);
  assert.equal(changed.code,0);
  assert.equal(changed.stdout.toString(),'42\n');
  counts.runs++;
  const reverted = build(root,{[root]:sample});
  assert(reverted.timings.restored);
  assert.deepEqual(reverted.wasm,first.wasm);
  console.log(JSON.stringify({environment,counts,cold:first.timings,edit:edit.timings,
    reverted:reverted.timings,cached:repeated.timings.cached,
    sha256:createHash('sha256').update(first.wasm).digest('hex'),
    elapsedMs:Math.round(performance.now()-start)}));
}
export {selfTest};
