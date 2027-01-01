// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {emitLoop,checkedTraceReturn} from '../loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), pc=0x480000, ctx=0x200000, data=0x500000;
const cases=[
  // body, X1, grant, charged prefix, retry position (null for short guard)
  [[0xf9400020],0,0,0,null],
  [[0xf9400020],0,1,0,null],
  [[0xf9400020],data,2048,2048,null],
  [[0xf9400020],0,2,0,0],
  [[0xf9400420],2**32+data,2048,0,0],
  [[0xf81ff020],pc,2,0,0],
  [[0xf8408420],mem.length-24,2048,6,0],
  [[0xf9400040,0xf9400020],mem.length-7,3072,1,1],
  [[0xf9400040,0xf9400043,0xf9000020],pc-7,4096,2,2],
];
const reports=[];
for(const [body,base,grant,spent,retry] of cases) {
  const words=[...body,0x14000000+(-body.length&0x3ffffff)];
  const path=words.map((w,i)=>{mem.writeUInt32LE(w,pc+4*i);return pc+4*i;});
  const {bytes}=emitLoop(memory,path);
  const f=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
  mem.fill(0,ctx,ctx+792);
  mem.writeBigUInt64LE(BigInt(pc),ctx+776);
  mem.writeBigUInt64LE(BigInt(base),ctx+8);
  mem.writeBigUInt64LE(BigInt(data),ctx+16);
  mem.writeBigUInt64LE(0xabcdef1234567890n,data);
  mem.fill(0xee,mem.length-24);
  mem.writeUInt32LE(13,ctx+768);
  const start=Buffer.from(mem.subarray(ctx,ctx+792));
  const left=f(BigInt(grant));
  const valid=(g,l)=>checkedTraceReturn(path,words,BigInt(g),l,mem,pc,pc+4*words.length);
  assert.equal(left,BigInt(grant-spent));
  assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(pc+4*(retry??0)));
  assert.ok(valid(grant,left));
  const end=Buffer.from(mem.subarray(ctx,ctx+784));
  reports.push([Number(left),end.subarray(8,16).toString('hex'),end.subarray(768).toString('hex')]);
  mem[ctx+783]^=128;
  assert.equal(valid(grant,left),false);
  end.copy(mem,ctx);
  assert.equal(valid(grant,BigInt(grant+1)),false);
  if(retry!==null) {
    mem.writeBigUInt64LE(BigInt(data),ctx+8);
    assert.equal(valid(grant,left),false);
  }
  start.copy(mem,ctx);
  if(spent) assert.equal(run(0,0,BigInt(spent),0,3),1);
  assert.deepEqual(mem.subarray(ctx,ctx+784),end);
}
console.log(JSON.stringify(reports));
