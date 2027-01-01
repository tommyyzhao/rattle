// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {deflateRawSync} from 'node:zlib';
import {emitLoop,checkTraceBranches} from '../loops.mjs';

const memory=new WebAssembly.Memory({initial:80});
const base=0x480000, mem=Buffer.from(memory.buffer);
const reports=[];
function capture(w,j,back) {
  const count=j+(back?1:2);
  const path=Array.from({length:count},(_,k)=>base+4*k);
  for(const pc of path) mem.writeUInt32LE(0xd503201f,pc);
  mem.writeUInt32LE(w+((back?-j:2)&0x7ffff)*32,path[j]);
  if(!back) mem.writeUInt32LE(0x14000000+((1-count)&0x3ffffff),path.at(-1));
  const e=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(e.bytes));
  assert.ok(checkTraceBranches(path,e));
  reports.push(Buffer.from(e.bytes.subarray(e.offsets[j],e.offsets[j+1])).toString('hex'));
}
const ops=Array.from({length:16},(_,c)=>0x54000000+c);
for(const top of [0x34,0x35,0xb4,0xb5]) for(let r=0;r<32;r++) ops.push(top*2**24+r);
for(const word of ops) for(const back of [false,true]) capture(word,1,back);
for(const j of [62,63,126,127,254,255,510,511]) capture(0x54000001,j,true);
for(const word of [0x14000000,0x94000000,0x17ffffff,0x97ffffff]) {
  mem.writeUInt32LE(0xd503201f,base);
  const path=word%2**26===0?[base]:[base,base+4];
  mem.writeUInt32LE(word,path.at(-1));
  const e=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(e.bytes));
  assert.ok(checkTraceBranches(path,e));
  reports.push(Buffer.from(e.bytes.subarray(e.offsets.at(-2),e.offsets.at(-1))).toString('hex'));
}
// A bounded compressed report keeps the complete byte census in one worker log.
console.log(deflateRawSync(Buffer.from(JSON.stringify(reports))).toString('base64'));
