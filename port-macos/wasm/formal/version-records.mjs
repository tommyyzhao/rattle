// SPDX-License-Identifier: Apache-2.0
// Recover the version blocks independently of the JS stage decoder.
// The proof starts at the first count byte, after the envelope and before
// the final checksum. BuildStages checks both envelopes and dependencies.
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';

const {buildStages}=await import(pathToFileURL(resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs')));
const {bodies,object}=buildStages('main.rt',{
  'main.rt':'mod math; fn main() { println!("{}",math::sum(10000)); }',
  'math.rt':'pub fn sum(n:u64)->u64 { let mut s=0u64; for i in 0..n {s += i;} s }',
});
function block(bytes,kind) {
  const line=bytes.indexOf(10);
  const [tag,id,stage]=bytes.subarray(0,line).toString('ascii').split(' ');
  assert.equal(tag,'rattle');
  assert.equal(stage,kind);
  const start=line+9, len=Number(bytes.readBigUInt64LE(line+1))-8;
  assert.ok(len>=2 && start+len+8<bytes.length);
  return {id,hex:bytes.subarray(start,start+len).toString('hex')};
}
console.log(JSON.stringify({bodies:block(bodies,'bodies'),object:block(object,'object')}));
