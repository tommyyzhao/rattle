// SPDX-License-Identifier: Apache-2.0
// Send complete images only. The checker independently supplies PCs and words.
import assert from 'node:assert/strict';
import {emitLoop} from '../loops.mjs';
const memory=new WebAssembly.Memory({initial:96});
const mem=Buffer.from(memory.buffer);
for(const [pc,ops] of [
  [0x400000,[0x9ac10810,0x9b018202,0xaa1003e0]],
  [0x400014,[0x8b010002,0xcb010042,0x8a000042,0xca010042,0x9b010042,0x9ac10c42,0x8b00001f]],
  [0x400000,[]],
]) {
  const path=[...ops,0x14000000+(-ops.length&0x3ffffff)].map((word,i)=>{
    mem.writeUInt32LE(word,pc+4*i);
    return pc+4*i;
  });
  const {bytes}=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(bytes));
  console.log(Buffer.from(bytes).toString('hex'));
}
