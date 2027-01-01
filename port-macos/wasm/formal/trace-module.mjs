// SPDX-License-Identifier: Apache-2.0
import {emitLoop} from '../loops.mjs';
import assert from 'node:assert/strict';

const memory=new WebAssembly.Memory({initial:80});
const mem=Buffer.from(memory.buffer);
const path=[0x480000,0x480004,0x480008,0x48000c];
for (const predicate of [0xb5000040,0x54000041]) {
  const words=[0x91000400,predicate,0x91000421,0x17fffffd];
  path.forEach((pc,j)=>mem.writeUInt32LE(words[j],pc));
  const {bytes}=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(bytes));
  console.log(Buffer.from(bytes).toString('hex'));
}
