// SPDX-License-Identifier: Apache-2.0
// Run once per mode. Compare the complete stdout receipts across workers.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const mode=process.argv[2];
assert.ok(['warm','cold'].includes(mode));
const {createCompiler,runProgram,CompileError}=await import(pathToFileURL(
  resolve(process.env.RATTLE_DIST??'.','rattle.mjs')));
const warm=mode==='warm', build=createCompiler({warm});
const digest=data=>createHash('sha256').update(data).digest('hex');
const helper=Buffer.from('pub fn value() -> u64 { 12345 }');
const files={'main.rt':'mod math; fn main() { println!("{}",math::value()); }','math.rt':helper};
function edit(text) {
  assert.equal(text.length,5);
  helper.write(text,helper.length-7,'ascii');
}
function compile(text,restored) {
  edit(text);
  const result=build('main.rt',files);
  assert.equal(Boolean(result.timings.restored),warm && restored);
  assert.ok(!result.timings.cached);
  for(const fast of [true,false]) {
    const output=runProgram(result.wasm,{fast});
    assert.equal(output.code,0);
    assert.equal(output.stdout.toString(),text+'\n');
    assert.equal(output.stderr.length,0);
  }
  console.log(text,digest(result.wasm),digest(result.stderr));
  return result.wasm;
}
const initial=compile('12345',false);
edit('false');
assert.throws(()=>build('main.rt',files),e=>{
  assert.ok(e instanceof CompileError);
  assert.equal(e.stage,'object');
  assert.ok(e.diagnostics.some(d=>d.file==='math.rt' && d.severity==='error'));
  console.log('type-error',digest(e.stderr),digest(JSON.stringify(e.diagnostics)));
  return true;
});
if(warm) {
  edit('12345');
  const prior=build('main.rt',files);
  assert.equal(prior.timings.cached,true);
  assert.deepEqual(prior.wasm,initial);
  prior.wasm.fill(0);
}
assert.notDeepEqual(compile('54321',true),initial);
