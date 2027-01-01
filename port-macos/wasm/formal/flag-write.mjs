// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {emitLoop} from '../loops.mjs';
const memory=new WebAssembly.Memory({initial:80});
const view=Buffer.from(memory.buffer), pc=0x400000;
for(const words of [
  [0xf1000400,0x54ffffe1], // SUBS X0,X0,#1 / B.ne head
  [0xab01001f,0x54000066,0xea020002,0x17fffffd], // CMN / B.vs / ANDS / B
  [0xb17fffe0,0xeb01001f,0x54ffffc2], // ADDS shifted literal / CMP / B.cs
  [0xea00001f,0x54000060,0xab010000,0x54ffffa5], // TST / B.eq / ADDS / B.pl
]) {
  const path=words.map((w,i)=>{
    view.writeUInt32LE(w,pc+4*i);
    return pc+4*i;
  });
  const {bytes}=emitLoop(memory,path);
  assert.ok(WebAssembly.validate(bytes));
  console.log(Buffer.from(bytes).toString('hex'));
}
