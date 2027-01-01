// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {emitLoop,compileLoop} from './loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), ctx=0x200000, pc=0x480000;
const window=mem.subarray(ctx,ctx+792);

function compare(ops,grants) {
  const words=[...ops,0x14000000+(-ops.length&0x3ffffff)];
  const path=words.map((w,i)=>{
    mem.writeUInt32LE(w,pc+4*i);
    return pc+4*i;
  });
  const {bytes}=emitLoop(memory,path);
  const raw=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
  const compiled=compileLoop(memory,path);
  const cost=BigInt(words.length);
  const initial=Buffer.alloc(window.length,0xa5);
  for(let i=0;i<31;i++)
    initial.writeBigUInt64LE([1n<<63n,0n,2n**64n-1n,BigInt(i+7)][i%4],8*i);
  initial.writeBigUInt64LE(0n,248);
  initial.writeUInt32LE(11,768);
  initial.writeBigUInt64LE(BigInt(pc),776);
  for(const grant of grants(cost)) {
    initial.copy(window);
    const spent=grant-grant%cost;
    if (spent) {
      assert.equal(run(0,0,spent,0,3),1);
      assert.equal(window.readBigUInt64LE(784),0n);
    }
    const expected=Buffer.from(window);
    // Decoder suspension publishes its balance at +784. The trace ABI
    // returns it directly and must preserve that entire previous slot.
    initial.copy(expected,784,784,792);
    for(const invoke of [raw,compiled]) {
      initial.copy(window);
      assert.equal(invoke(grant),grant%cost);
      assert.deepEqual(window,expected,`cost ${cost}, grant ${grant}`);
    }
  }
}

test('register traces preserve residual fuel and context through chunk boundaries',()=>{
  const bases=[0x9ac00800,0x9ac00c00,0x8b000000,0xcb000000,0x8a000000,
    0xaa000000,0xca000000,0x9b000000,0x9b008000];
  let seed=83411;
  const random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)>>>16)&31;
  for(const count of [0,1,2,8,9,30,62,63,64,126,127,128,255,510,511]) {
    const ops=Array.from({length:count},(_,j)=>bases[j%9]+random()+32*random()+
      65536*random()+(j%9>=7?1024*random():0));
    compare(ops,n=>[0n,n-1n,n,n+1n,2n*n-1n,7n*n+1n,1024n*n-1n,1024n*n,1025n*n+3n]);
  }
});

test('all residuals after quotient and remainder with aliases and discarded writes',()=>{
  compare([0x9ac10810,0x9b018202,0xaa1003e0,0x9ac20c00,0x8b00001f],
    n=>Array.from({length:Number(n)*4},(_,i)=>BigInt(i)));
});

test('resuming a saved context cannot turn X31 into a live operand',()=>{
  mem.writeUInt32LE(0xaa1f03e0,pc); // ORR X0,XZR,XZR
  mem.writeUInt32LE(0x17ffffff,pc+4);
  for(const mode of [3,4,5]) {
    window.fill(0);
    window.writeBigUInt64LE(37n,248);
    window.writeBigUInt64LE(BigInt(pc),776);
    run(pc,0,2n,0,mode);
    assert.equal(window.readBigUInt64LE(0),0n);
    assert.equal(window.readBigUInt64LE(248),0n);
    assert.equal(window.readBigUInt64LE(776),BigInt(pc));
    assert.equal(window.readBigUInt64LE(784),0n);
  }
});

test('compiler checkpoint resume reads zero before the next host call',()=>{
  const stop=new Error('observed host call');
  let observed;
  const guest=new WebAssembly.Instance(vm,{env:{fault:assert.fail,syscall(n){
    observed=n;
    throw stop;
  }}}).exports;
  const bytes=Buffer.from(guest.memory.buffer);
  bytes.writeBigUInt64LE(37n,ctx+248);
  bytes.writeBigUInt64LE(BigInt(pc),ctx+776);
  bytes.writeBigUInt64LE(2n,ctx+784);
  bytes.writeUInt32LE(0xaa1f03e0,pc);
  bytes.writeUInt32LE(0xd63f0380,pc+4);
  assert.throws(()=>guest.run(0,0,2n,0,2),err=>err===stop);
  assert.equal(observed,0n);
});
