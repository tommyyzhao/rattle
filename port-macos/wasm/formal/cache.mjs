// SPDX-License-Identifier: Apache-2.0
// Exercise one private cache entry across edits, memory growth and
// exact chunk boundaries. Record the raw Wasm replies for Lean.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {compileLoop,emitLoop} from '../loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const base=0x480000,ctx=0x200000;
const pcs=[base,base+4,base+64,base+68];
// ADD X0, X0, #1; B +60; SUB X1, X1, #1; CBNZ X1, -68
const code=[0x91000400,0x1400000f,0xd1000421,0xb5000001+((-17&0x7ffff)*32)];
let mem=Buffer.from(memory.buffer);
code.forEach((w,i)=>mem.writeUInt32LE(w,pcs[i]));
const path=pcs.slice(), compiled=compileLoop(memory,path);
const raw=new WebAssembly.Instance(new WebAssembly.Module(emitLoop(memory,path).bytes),
  {e:{m:memory}}).exports.f;
path.fill(0);
const state=()=>mem.subarray(ctx,ctx+792);
function reset(count) {
  state().fill(0);
  state().writeBigUInt64LE(BigInt(count),8);
  state().writeBigUInt64LE(BigInt(base),776);
  state().writeBigUInt64LE(99n,784);
}
function check(count,fuel,report) {
  reset(count);
  const left=compiled(fuel), actual=Buffer.from(state());
  const used=4n*(BigInt(count)<fuel/4n?BigInt(count):fuel/4n);
  assert.equal(left,fuel-used);
  reset(count);
  assert.equal(run(0,0,used,0,3),1);
  state().writeBigUInt64LE(99n,784);
  assert.deepEqual(actual,state());
  if(!report) return;

  // The raw invocation limit is fixed independently of the wrapper.
  // Stop on any partial chunk, side exit or exhaustion of the loan.
  reset(count);
  const replies=[];
  let budget=fuel;
  do {
    const loan=budget>4096n?4096n:budget;
    const remain=raw(loan);
    const pc=state().readBigUInt64LE(776);
    replies.push([Number(loan),Number(remain),Number(pc),Number(state().readBigUInt64LE(8))]);
    budget-=loan-remain;
    if(remain || pc!==BigInt(base)) break;
  } while(budget);
  assert.equal(left,budget);
  assert.deepEqual(state(),actual);
  console.log(JSON.stringify([count,String(fuel),replies,String(left),Number(actual.readBigUInt64LE(776))]));
}
for(const grow of [false,true]) {
  if(grow) {
    memory.grow(1);
    mem=Buffer.from(memory.buffer);
  }
  for(const pc of pcs) for(let j=0;j<4;j++) for(let bit=0;bit<8;bit++) {
    reset(2050);
    mem[pc+j]^=1<<bit;
    const before=Buffer.from(state());
    assert.equal(compiled(9000n),9000n);
    assert.deepEqual(state(),before);
    mem[pc+j]^=1<<bit;
    check(3,100n,false);
  }
  // Editing the gap between recorded addresses does not invalidate code.
  mem[base+32]^=1;
  for(const count of [1,1023,1024,1025,2048,2049])
    for(const fuel of [0n,3n,4n,4095n,4096n,4097n,8192n,8195n,16391n,(1n<<64n)-1n])
      check(count,fuel,grow && (count===1024 || count===2049));
}

// Keep a real load/store trace across a change in the number of pages.
// The destination is initially outside memory. The load has committed
// when the store retries, so only one instruction has been charged.
const load=base+128, src=base+513, dst=mem.length+3;
const transfers=[0xf9400020,0xf9000040,0x17fffffe]; // LDR X0,[X1]; STR X0,[X2]; B -8
transfers.forEach((word,i)=>mem.writeUInt32LE(word,load+4*i));
const copy=compileLoop(memory,transfers.map((_,i)=>load+4*i));
function start(value) {
  reset(src);
  state().writeBigUInt64LE(BigInt(dst),16);
  state().writeBigUInt64LE(BigInt(load),776);
  mem.writeBigUInt64LE(value,src);
}
start(42n);
assert.equal(copy(6147n),6146n);
assert.equal(state().readBigUInt64LE(0),42n);
assert.equal(state().readBigUInt64LE(776),BigInt(load+4));
memory.grow(1);
mem=Buffer.from(memory.buffer);
for(const value of [0n,1n,1n<<63n,(1n<<64n)-1n]) {
  start(value);
  mem.writeBigUInt64LE(~value&((1n<<64n)-1n),dst);
  assert.equal(copy(6149n),2n);
  assert.equal(mem.readBigUInt64LE(dst),value);
  const actual=Buffer.from(state());
  start(value);
  mem.writeBigUInt64LE(~value&((1n<<64n)-1n),dst);
  assert.equal(run(0,0,6147n,0,3),1);
  state().writeBigUInt64LE(99n,784);
  assert.deepEqual(state(),actual);
  assert.equal(mem.readBigUInt64LE(dst),value);
}
