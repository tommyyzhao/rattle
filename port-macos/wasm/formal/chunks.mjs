// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop,checkedTraceReturn} from '../loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), pc=0x480000, ctx=0x200000;
const words=[0xf8408420,0x17ffffff]; // LDR X0,[X1],#8 then B to the head
const path=words.map((w,i)=>{mem.writeUInt32LE(w,pc+4*i);return pc+4*i;});
const {bytes}=emitLoop(memory,path);
const raw=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
// Capture the actual wrapper calls. Install the observer only while the
// synchronous factory binds the export, then restore the native constructor.
const observed=[];
const Instance=WebAssembly.Instance;
let compiled;
try {
  WebAssembly.Instance=new Proxy(Instance,{
    construct(target,args) {
      const {f}=new target(...args).exports;
      return {exports:{f(grant) {
        const left=f(grant);
        observed.push([Number(grant),Number(left),Number(mem.readBigUInt64LE(ctx+8))]);
        return left;
      }}};
    },
  });
  compiled=compileLoop(memory,path);
} finally {
  WebAssembly.Instance=Instance;
}
const frame=mem.subarray(ctx,ctx+792), results=[];
for(let k=1;k<=2050;k++) mem.writeBigUInt64LE((1n<<63n)+BigInt(k),mem.length-8*k);
for(const laps of [1023,1024,1025,2047,2048,2049]) {
  for(const fuel of [2047,2048,2049,4096,4097,6145]) {
    const charged=2*Math.min(laps,Math.floor(fuel/2));
    frame.fill(0);
    frame.writeBigUInt64LE(BigInt(mem.length-8*laps),8);
    frame.writeBigUInt64LE(BigInt(pc),776);
    const start=Buffer.from(frame);
    observed.length=0;
    const left=compiled(BigInt(fuel)), final=Buffer.from(frame);
    assert.equal(left,BigInt(fuel-charged));
    assert.equal(frame.readBigUInt64LE(8),BigInt(mem.length-8*laps+4*charged));
    assert.equal(frame.readBigUInt64LE(776),BigInt(pc));
    start.copy(frame);
    const calls=[];
    let remaining=fuel;
    do {
      const grant=Math.min(remaining,2048), returned=raw(BigInt(grant));
      assert.ok(checkedTraceReturn(path,words,BigInt(grant),returned,mem,pc,pc+8));
      calls.push([grant,Number(returned),Number(frame.readBigUInt64LE(8))]);
      remaining-=grant-Number(returned);
      if(returned) break;
    } while(remaining);
    assert.deepEqual(observed,calls);
    assert.equal(remaining,Number(left));
    assert.deepEqual(frame,final);
    start.copy(frame);
    assert.equal(run(0,0,BigInt(charged),0,3),1);
    assert.deepEqual(frame,final);
    for(const at of path) {
      start.copy(frame);
      mem[at]^=1;
      assert.equal(compiled(BigInt(fuel)),BigInt(fuel));
      assert.deepEqual(frame,start);
      mem[at]^=1;
    }
    assert.deepEqual(observed,calls);
    results.push([laps,fuel,remaining,calls]);
  }
}
// Post-index stores must persist across chunks and stop before the first
// code byte, including when the next grant starts at that exact boundary.
mem.writeUInt32LE(0xf8008420,pc);
const store=compileLoop(memory,path);
const code=Buffer.from(mem.subarray(pc,pc+8));
for(const laps of [1023,1024,1025,2047,2048,2049]) {
  const data=mem.subarray(pc-8*laps-8,pc);
  data.fill(0x91);
  frame.fill(0);
  frame.writeBigUInt64LE(0x8090a0b0c0d0e0f0n);
  frame.writeBigUInt64LE(BigInt(pc-8*laps),8);
  frame.writeBigUInt64LE(BigInt(pc),776);
  const start=Buffer.from(frame);
  assert.equal(store(6145n),6145n-2n*BigInt(laps));
  const final=Buffer.from(frame), written=Buffer.from(data);
  assert.equal(frame.readBigUInt64LE(8),BigInt(pc));
  assert.deepEqual(mem.subarray(pc,pc+8),code);
  assert.equal(data.readBigUInt64LE(0),0x9191919191919191n);
  for(let i=1;i<=laps;i++) assert.equal(data.readBigUInt64LE(8*i),0x8090a0b0c0d0e0f0n);
  data.fill(0x91);
  start.copy(frame);
  assert.equal(run(0,0,2n*BigInt(laps),0,3),1);
  assert.deepEqual(frame,final);
  assert.deepEqual(data,written);
}
console.log(JSON.stringify(results));
