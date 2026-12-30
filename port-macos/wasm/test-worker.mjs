// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve,join} from 'node:path';

const dist = resolve(process.env.RATTLE_DIST ?? '.build/dist');
const {createWorker} = await import(pathToFileURL(join(dist,'rattle.mjs')));

test('a cancelled or timed-out job releases its worker',async t=>{
  const worker = createWorker();
  t.after(()=>worker.close());
  const abort = new AbortController();
  const app = readFileSync(process.env.RATTLE_TEST_APP ?? join(dist,'sample.wasm'));
  const job = worker.compile('main.rt',{'main.rt':'fn main() {}'},{signal:abort.signal});
  await assert.rejects(worker.run(app),/busy/);
  abort.abort();
  await assert.rejects(job,{name:'AbortError'});
  await assert.rejects(worker.run(app,{signal:abort.signal}),{name:'AbortError'});
  await assert.rejects(worker.compile('main.rt',{'main.rt':'fn main() {}'},{timeout:1}),/timed out/);
  await assert.rejects(worker.run(app,{timeout:-1}),/invalid timeout/);
  await assert.rejects(worker.run(app,{maxOutput:0,args:['10']}),/output limit/);
  const {code,stdout} = await worker.run(app,{args:['10']});
  assert.equal(code,0);
  assert.equal(stdout.toString(),'sum(10) = 88\n');
  const panic = await worker.run(app,{args:['invalid']});
  assert.equal(panic.code,132);
  assert.match(panic.stderr.toString(),/panic|unwrap/);
  const missing = await worker.run(app);
  assert.equal(missing.code,132);
  assert.match(missing.stderr.toString(),/Option::unwrap/);
  assert.equal((await worker.run(app,{args:['10']})).code,0);
  await worker.close();
  await assert.rejects(worker.run(app),/closed/);
});
