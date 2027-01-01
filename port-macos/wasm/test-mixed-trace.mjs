// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop} from './loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), base=0x480000;
const state=mem.subarray(0x200000,0x200000+792);
const getPC=()=>Number(state.readBigUInt64LE(776));

function program(words,indices=words.map((_,i)=>i)) {
  words.forEach((w,j)=>mem.writeUInt32LE(w,base+4*j));
  const path=indices.map(i=>base+4*i), n=BigInt(path.length);
  const raw=new WebAssembly.Instance(new WebAssembly.Module(emitLoop(memory,path).bytes),
    {e:{m:memory}}).exports.f;
  const compiled=compileLoop(memory,path);
  return (x,flags,grant)=>{
    const initial=Buffer.alloc(792);
    for(const [r,value] of [x,1n,11n,5n].entries()) initial.writeBigUInt64LE(value,r*8);
    initial.writeUInt32LE(flags,768);
    initial.writeBigUInt64LE(BigInt(base),776);
    initial.writeBigUInt64LE(123n,784);
    initial.copy(state);
    // Discover the first divergent edge by executing exactly one guest
    // instruction at a time, independent of the trace predicate and cost.
    let left=grant;
    outer: while(left>=n) {
      for(let i=0;i<path.length;i++) {
        assert.equal(getPC(),path[i]);
        assert.equal(run(0,0,1n,0,3),1);
        assert.equal(state.readBigUInt64LE(784),0n);
        left--;
        if(getPC()!==path[(i+1)%path.length]) break outer;
      }
    }
    const expected=Buffer.from(state);
    expected.writeBigUInt64LE(123n,784);
    for(const invoke of [raw,compiled]) {
      initial.copy(state);
      assert.equal(invoke(grant),left);
      assert.deepEqual(state,expected);
    }
    return {left,pc:getPC(),x:state.readBigUInt64LE(0),y:state.readBigUInt64LE(16)};
  };
}

test('the first divergent edge sees fresh operands and prevents later writes',()=>{
  const fall=program([0xcb010000,0xb4000060,0x8b030042,0x17fffffd]);
  assert.deepEqual(fall(3n,0,19n),{left:9n,pc:base+16,x:0n,y:21n});
  const taken=program([0xcb010000,0x35000040,0x8b030042,0xca020042,0x54ffff81],[0,1,3,4]);
  assert.deepEqual(taken(0x100000001n,0,12n),{left:10n,pc:base+8,x:0x100000000n,y:11n});
  const tail=program([0xb4000020,0xcb010000,0xb5ffffc0]);
  for(const grant of [0n,2n,3n,4n,8n,9n,10n,3071n,3072n,3073n,4097n])
    for(const x of [0n,1n,2n,3n,1025n]) tail(x,0,grant);
});

test('all flag values and conditions on both recorded successors',()=>{
  for(let c=0;c<16;c++) {
    const words=[0x8b030042,0x54000040+c,0x17fffffe,0x17fffffd];
    for(const next of [2,3]) {
      const check=program(words,[0,1,next]);
      for(let flags=0;flags<16;flags++) check(0n,flags,11n);
    }
  }
});

test('a branch may leave on either side of a signed LEB charge boundary',()=>{
  for(const j of [0,1,62,63,64,126,127,128,509,510]) {
    const words=[...Array(j).fill(0x8b030042),0xb4000040,0x14000000+0x4000000-j-1];
    const check=program(words);
    const cost=BigInt(words.length);
    assert.equal(check(0n,0,cost).left,1n);
    assert.equal(check(1n,0,cost*2n+1n).left,1n);
  }
});
