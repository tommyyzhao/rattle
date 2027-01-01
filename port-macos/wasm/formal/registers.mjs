// SPDX-License-Identifier: Apache-2.0
// Emit one trace per destination rotation. Match the whole shell against
// a NOP loop, then return only the register instructions for Lean.
import assert from 'node:assert/strict';
import {emitLoop} from '../loops.mjs';

const memory=new WebAssembly.Memory({initial:80});
const mem=Buffer.from(memory.buffer), pc=0x480000;
const bases=[0x9ac00800,0x9ac00c00,0x8b000000,0xcb000000,0x8a000000,
  0xaa000000,0xca000000,0x9b000000,0x9b008000];
function moduleBytes(words) {
  const path=[...words,0x17fffff7].map((word,j)=>{
    mem.writeUInt32LE(word,pc+4*j);
    return pc+4*j;
  });
  const {bytes}=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(bytes));
  return Buffer.from(bytes);
}
const empty=moduleBytes(bases.map(()=>0xd503201f));
const start=empty.indexOf(Buffer.from([32,0,66,10,84,13,1]))+7;
assert.ok(start>7);
assert.deepEqual([...empty.subarray(start,start+7)],[32,0,66,10,125,33,0]);
const rows=[];
for(let k=0;k<32;k++) {
  const words=bases.map((base,j)=>base+((k+j)&31)+32*((3*k+j)&31)+
    65536*((5*k+1+j)&31)+(j<7?0:1024*((7*k+j)&31)));
  const bytes=moduleBytes(words);
  const end=start+bytes.length-empty.length;
  const locals=empty.indexOf(Buffer.from([1,37,126]));
  assert.ok(locals>0);
  assert.deepEqual(bytes.subarray(locals,start),empty.subarray(locals,start));
  assert.deepEqual(bytes.subarray(end),empty.subarray(start));
  rows.push(bytes.subarray(start,end).toString('hex'));
  if(k===0) {
    // First instruction is UDIV X0,X0,X1. The substitute is valid Wasm.
    assert.equal(bytes[start+12],128);
    bytes[start+12]=127;
    assert.ok(WebAssembly.validate(bytes));
  }
}
console.log(JSON.stringify(rows));
