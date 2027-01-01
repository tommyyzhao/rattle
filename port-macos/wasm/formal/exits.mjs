// SPDX-License-Identifier: Apache-2.0
// Read actual Wasm return values and compare each charged prefix with
// the ARM64 interpreter. Include the context PC, flags and registers.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {emitLoop,traceReturn,checkedTraceReturn} from '../loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), base=0x480000, ctx=0x200000;
const results=[];
for (const [words,x] of [
  [[0x91000400,0x17ffffff],1],
  [[0xd61f0000,0x17ffffff],base+12],
  [[0xd503201f,0xf9400020,0x17fffffe],0],
  [[0xb5000040,0x17ffffff],1],
  [[0xd503201f,0xb5ffffc0,0x17fffffe],1],
  [[0xf1000400,0x54ffffe1],1],
  [[0xf1000400,0x54ffffe1],1024],
  [[0x35000000],0],
]) {
  const path=words.map((w,i)=>{
    mem.writeUInt32LE(w,base+4*i);
    return base+4*i;
  });
  const {bytes}=emitLoop(memory,path);
  const f=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
  const n=words.length, rows=[];
  for (const grant of [0,n-1,n,n+1,1024*n-1,1024*n]) {
    mem.fill(0,ctx,ctx+792);
    mem.writeBigUInt64LE(BigInt(base),ctx+776);
    mem.writeBigUInt64LE(BigInt(x),ctx);
    const start=Buffer.from(mem.subarray(ctx,ctx+792));
    const left=f(BigInt(grant)), pc=mem.readBigUInt64LE(ctx+776);
    assert.ok(traceReturn(path,words,BigInt(grant),left,pc));
    assert.equal(traceReturn(path,words,BigInt(grant),left,pc^1n),false);
    assert.ok(checkedTraceReturn(path,words,BigInt(grant),left,mem,base,base+4*n));
    const x0=mem.readBigUInt64LE(ctx), flags=mem.readUInt32LE(ctx+768);
    assert.ok(x0<2n**32n);
    assert.ok(mem.subarray(ctx+8,ctx+31*8).every(b=>b===0));
    const end=Buffer.from(mem.subarray(ctx,ctx+784));
    start.copy(mem,ctx);
    const spent=BigInt(grant)-left;
    if (spent) assert.equal(run(0,0,spent,0,3),1);
    assert.deepEqual(mem.subarray(ctx,ctx+784),end);
    rows.push([grant,Number(left),Number(pc),Number(x0),flags,mem.length/65536]);
  }
  results.push([words,rows]);
}
console.log(JSON.stringify(results));
