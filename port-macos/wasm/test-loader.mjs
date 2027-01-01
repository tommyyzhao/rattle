// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import test from 'node:test';
import {pathToFileURL} from 'node:url';
import {packageProgram} from './host.mjs';

const cli=resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs');
const {runProgram,createWorker}=await import(pathToFileURL(cli));
const runtime=readFileSync(new URL('.build/vm.wasm',import.meta.url));
const elf=Buffer.alloc(512);
for(const [at,x] of [[0,0x464c457f],[16,0xb70003],[24,256],[32,64],[56,1],
  [4,0x010102],[20,1],[52,64+56*65536],[64,1],[68,5],[96,512],[104,512],[328,0x1000005c],[332,0x17ffffcd],
  [128,0xd2800547],[132,0xd2801ce0],[136,0xd63f0380]]) elf.writeUInt32LE(x,at);
const app=packageProgram(runtime,elf);
const custom=Buffer.from([0,1,0]);
const short=Buffer.from(app);
short.writeUInt32LE(511,app.length-elf.length+96);
// V8 permits overlong LEBs. Keep their numerical values and adjust the
// enclosing section size for the extra byte in the second mutation.
const p=runtime.length;
assert.deepEqual([...app.subarray(p,p+3)],[11,138,4]);
const longSection=Buffer.concat([app.subarray(0,p+2),Buffer.from([132,0]),app.subarray(p+3)]);
const longPayload=Buffer.concat([app.subarray(0,p+12),Buffer.from([132,0]),app.subarray(p+13)]);
longPayload[p+1]++;
const wrong=[
  longSection,longPayload,
  Buffer.concat([app,custom]),
  Buffer.concat([app.subarray(0,8),custom,app.subarray(8)]),
  short,
];
const rejected=/runtime bytes|data section|mapped file|active segment length/;
test('only canonical packages from the matching VM reach the guest',async t=>{
  const worker=createWorker();
  t.after(()=>worker.close());
  assert.equal(runProgram(new Uint8Array(app)).code,42);
  for(const bytes of wrong) {
    assert.ok(WebAssembly.validate(bytes));
    assert.throws(()=>runProgram(bytes),rejected);
    await assert.rejects(worker.run(bytes),rejected);
  }
  assert.equal((await worker.run(app)).code,42);
});
test('file, pipe and development runners use the same package check',t=>{
  const tmp=mkdtempSync(join(tmpdir(),'rattle-loader-'));
  t.after(()=>rmSync(tmp,{recursive:true,force:true}));
  const file=join(tmp,'app.wasm');
  for(const args of [[cli,'run'],[cli,'run','--stdin'],['run.mjs']]) {
    function run(bytes) {
      writeFileSync(file,bytes);
      return spawnSync(process.execPath,[...args,file],{encoding:'utf8',input:'',timeout:15000});
    }
    assert.equal(run(app).status,42);
    for(const bytes of wrong) {
      const result=run(bytes);
      assert.notEqual(result.status,42);
      assert.match(result.stderr,rejected);
    }
  }
});
