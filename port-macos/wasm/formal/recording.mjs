// SPDX-License-Identifier: Apache-2.0
// Compare the real recorder against uninstrumented execution. Check the
// entire suspended context, including the two vector banks and NZCV.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop} from '../loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), ctx=0x200000, head=0x480000, tape=0x240000;
const saved=mem.subarray(ctx,ctx+792);
function initial(pc=head) {
  saved.fill(0x59);
  saved.writeBigUInt64LE(24n,0); // sched_yield
  saved.writeBigUInt64LE(0n,248);
  saved.writeUInt32LE(6,768);
  saved.writeBigUInt64LE(BigInt(pc),776);
}
let checks=0, compiled=0;
function observe(length,grant,kind='loop') {

  const n=Math.min(length,512,grant);
  for(let i=0;i<length;i++) mem.writeUInt32LE(0x91000421,head+4*i); // add x1,x1,#1
  const last=kind==='call'?0xd63f0380:kind==='low'?0xd61f0040:0x14000000+((1-length)&0x3ffffff);
  mem.writeUInt32LE(last,head+4*(length-1));
  const reset=()=>{
    initial();
    saved.writeBigUInt64LE(0x3ffffcn,16);
  };
  reset();
  const call=kind==='call' && n===length;
  assert.equal(run(0,0,BigInt(n),0,3),call?2:1);
  const expected=Buffer.from(saved);
  expected.writeBigUInt64LE(BigInt(grant-n),784);
  reset();
  mem.fill(0xee,tape,tape+4*513);
  const event=run(head,0,BigInt(grant),0,5);
  const complete=kind==='loop' && n===length && n<grant;
  assert.equal(event,call?2:complete?n+3:1);
  assert.deepEqual(saved,expected);
  const path=Array.from(new Uint32Array(memory.buffer,tape,n));
  assert.deepEqual(path,Array.from({length:n},(_,i)=>head+4*i));
  assert.equal(mem.readUInt32LE(tape+4*n),0xeeeeeeee);
  const row=[length,grant,kind,event,path.length,Number(saved.readBigUInt64LE(784)),Number(saved.readBigUInt64LE(776))];
  if(complete) {
    const invoke=compileLoop(memory,path);
    assert.ok(invoke);
    const left=BigInt(grant-n);
    const rem=invoke(left);
    assert.equal(rem,left%BigInt(n));
    const actual=Buffer.from(saved);
    reset();
    assert.equal(run(0,0,BigInt(grant)-rem,0,3),1);
    saved.writeBigUInt64LE(left,784); // the trace returns fuel separately
    assert.deepEqual(actual,saved);
    compiled++;
  }
  checks++;
  return row;
}
for(let n=1;n<=513;n++) {
  observe(n,n);
  observe(n,n+1);
  observe(n,n+1,'call');
}
for(const n of [1,2,31,128,511,512,513]) {
  for(const kind of ['loop','call','low']) console.log(JSON.stringify(observe(n,2*n+3,kind)));
}
for(const address of [0x3ffffc,head+2**32]) {
  initial(address);
  mem.writeUInt32LE(0xaaaaaaaa,tape);
  assert.equal(run(head,0,10n,0,5),1);
  assert.equal(saved.readBigUInt64LE(784),10n);
  assert.equal(saved.readBigUInt64LE(776),BigInt(address));
  assert.equal(mem.readUInt32LE(tape),0xaaaaaaaa);
}
assert.equal(checks,1560);
assert.equal(compiled,518);
