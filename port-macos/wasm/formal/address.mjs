// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {deflateRawSync} from 'node:zlib';
import {emitLoop} from '../loops.mjs';
import {readTrace} from '../trace-reader.mjs';

const memory=new WebAssembly.Memory({initial:80}), mem=Buffer.from(memory.buffer);
const pc=0x480000, path=[pc,pc+4], rows=[];
mem.writeUInt32LE(0x17ffffff,pc+4);
for(let size=0;size<4;size++) for(let kind=0;kind<4;kind++) {
  if(kind>=2 && size+kind>4) continue;
  for(let mode=0;mode<=4;mode++) {
    const imms=mode===4?[0,1,2048,4095]:[-256,-65,-1,0,64,255];
    for(const [k,imm] of imms.entries()) {
      const n=[0,1,30,mode%2?29:31,15,7][k];
      const field=mode===4 ? 0x39000000+imm*1024 :
        0x38000000+(imm&511)*4096+mode*1024;
      const w=size*2**30+kind*2**22+field+32*n+(k%2?n:31);
      mem.writeUInt32LE(w,pc);
      const {bytes,words}=emitLoop(memory,path);
      assert.ok(WebAssembly.validate(bytes));
      const spans=readTrace(path,words,bytes,mem.length);
      assert.ok(spans);
      const code=Buffer.from(bytes.subarray(spans[0],spans[1]));
      const guard=code.indexOf(Buffer.from([33,36]))+2;
      const post=code.indexOf(Buffer.from([12,2,11]),guard)+3;
      const end=code.indexOf(Buffer.from([32,36,167]),post)+3;
      assert.ok(guard>2 && post>guard && end>post);
      const wrong=bytes.slice();
      // Substitute another base register, or change i64.const 0 to 1.
      wrong[spans[0]+1]=n===0?2:1;
      assert.ok(WebAssembly.validate(wrong));
      assert.equal(readTrace(path,words,wrong,mem.length),undefined);
      rows.push([code.subarray(0,guard),code.subarray(guard,post),
        code.subarray(post,end)].map(x=>x.toString('hex')));
    }
  }
}
assert.equal(rows.length,364);
console.log(deflateRawSync(Buffer.from(JSON.stringify(rows))).toString('base64'));
