// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {emitLoop} from '../loops.mjs';

const memory=new WebAssembly.Memory({initial:80});
const mem=Buffer.from(memory.buffer), base=0x400000;
for(const [words,order] of [
  // SUB X0,X0,X1 / CBZ X0,+12 / ADD X2,X2,X3 / B head
  [[0xcb010000,0xb4000060,0x8b030042,0x17fffffd],[0,1,2,3]],
  // The observed CBNZ skips one instruction. B.ne may leave at the end.
  [[0xcb010000,0x35000040,0x8b030042,0xca020042,0x54ffff81],[0,1,3,4]],
  // The first predicate has coincident edges. The last tests updated X0.
  [[0xb4000020,0xcb010000,0xb5ffffc0],[0,1,2]],
  // A direct skip, an internal flag exit, and a discarded destination.
  [[0x14000002,0xd503201f,0x54000060,0x8b01001f,0x17fffffc],[0,2,3,4]]
]) {
  words.forEach((w,j)=>mem.writeUInt32LE(w,base+4*j));
  const {bytes}=emitLoop(memory,order.map(i=>base+4*i));
  assert.ok(WebAssembly.validate(bytes));
  console.log(Buffer.from(bytes).toString('hex'));
}
