// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {deflateRawSync} from 'node:zlib';
import {emitLoop,compileLoop} from '../loops.mjs';
import {readTrace} from '../trace-reader.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), ctx=0x200000, pc=0x480000, data=0x500000;
// Store each incoming X register, then replace all 31. X30 is the base until the final load.
const regs=Array.from({length:31},(_,i)=>i);
const words=[...regs.map(i=>0xf9000000+1024*i+30*32+i),
  ...regs.map(i=>0xf9400000+1024*(32+i)+30*32+i),0x17ffffc2];
const path=words.map((w,i)=>{mem.writeUInt32LE(w,pc+4*i);return pc+4*i;});
const {bytes}=emitLoop(memory,path);
const spans=readTrace(path,words,bytes,mem.length);
assert.ok(spans);
const instantiate=image=>new WebAssembly.Instance(new WebAssembly.Module(image),{e:{m:memory}}).exports.f;
const entry=Buffer.from(bytes).indexOf(Buffer.from([65,128,128,128,1,41,3,0,33,1]));
assert.ok(entry>0);
const pre=bytes.slice(entry,spans[0]), post=bytes.slice(spans.at(-1));
const source=Buffer.from(post).indexOf(Buffer.from([32,1,55,3,0]));
assert.ok(source>0);
const code=Buffer.from(mem.subarray(pc,pc+4*words.length));
const frame=mem.subarray(ctx-8,ctx+800), window=mem.subarray(data-8,data+520);
const beforeCode=mem.subarray(pc-120,pc);
function reset(pointer) {
  for(let i=0;i<frame.length;i++) frame[i]=(73*i+41)&255;
  for(let i=0;i<window.length;i++) window[i]=(117*i+59)&255;
  beforeCode.fill(0xce);
  mem.writeBigUInt64LE(BigInt(pointer),ctx+240);
}
for(const run of [instantiate(bytes),compileLoop(memory,path)]) {
  for(const [pointer,grant,spent] of [[data,62,0],[data,63,63],[data,64,63],
      [pc-120,63,15],[data+2**32,63,0]]) {
    reset(pointer);
    const state=Buffer.from(frame), target=Buffer.from(window), prior=Buffer.from(beforeCode);
    if(spent===63) {
      state.copy(target,8,8,256);
      target.copy(state,8,264,512);
    }
    if(spent===15) state.copy(prior,0,8,128);
    state.writeBigUInt64LE(BigInt(pc+(spent===15?60:0)),784);
    assert.equal(run(BigInt(grant)),BigInt(grant-spent));
    assert.deepEqual(frame,state);
    assert.deepEqual(window,target);
    assert.deepEqual(beforeCode,prior);
    assert.deepEqual(mem.subarray(pc,pc+code.length),code);
  }
}
// Alias X0's destination or source to X1. Both still validate in V8.
for(const at of [entry+9,spans.at(-1)+source+1]) {
  const wrong=bytes.slice();
  assert.equal(wrong[at],1);
  wrong[at]=2;
  assert.ok(WebAssembly.validate(wrong));
  assert.equal(readTrace(path,words,wrong,mem.length),undefined);
  reset(data);
  const value=mem.readBigUInt64LE(ctx);
  assert.equal(instantiate(wrong)(0n),0n);
  assert.notEqual(mem.readBigUInt64LE(ctx),value);
}
console.log(deflateRawSync(JSON.stringify([[...pre],[...post]])).toString('base64'));
