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
      const row=split(bytes,spans,0), end=row[2];
      const wrong=bytes.slice();
      // Substitute another base register, or change i64.const 0 to 1.
      wrong[spans[0]+1]=n===0?2:1;
      assert.ok(WebAssembly.validate(wrong));
      assert.equal(readTrace(path,words,wrong,mem.length),undefined);
      // Move the memory operand by one byte, retaining a valid module.
      const shifted=bytes.slice(), offset=spans[0]+end+(kind===0?4:2);
      assert.equal(shifted[offset],0);
      shifted[offset]=1;
      assert.ok(WebAssembly.validate(shifted));
      assert.equal(readTrace(path,words,shifted,mem.length),undefined);
      rows.push(row);
    }
  }
}
assert.equal(rows.length,364);
function split(bytes,spans,j) {
  const code=Buffer.from(bytes.subarray(spans[j],spans[j+1]));
  const guard=code.indexOf(Buffer.from([33,36]))+2;
  const post=code.indexOf(Buffer.from([12,2,11]),guard)+3;
  const end=code.indexOf(Buffer.from([32,36,167]),post)+3;
  assert.ok(guard>2 && post>guard && end>post);
  return [guard,post,end,code.toString('hex')];
}

// A post-indexed store, signed byte reload, halfword round trip, then
// a second store/load through X6. The final backedge is outside the proof.
const chain=[0xf8008420,0x389ff022,0x79000422,0x79400423,0xf90000c3,0xf94000c5,0x17fffffa];
const sites=chain.map((w,i)=>{mem.writeUInt32LE(w,pc+4*i);return pc+4*i;});
const emitted=emitLoop(memory,sites);
assert.ok(WebAssembly.validate(emitted.bytes));
const spans=readTrace(sites,chain,emitted.bytes,mem.length);
assert.ok(spans);
const sequence=chain.slice(0,-1).map((_,j)=>split(emitted.bytes,spans,j));
const guest=mem.subarray(pc,pc+4*chain.length).toString('hex');
console.log(deflateRawSync(Buffer.from(JSON.stringify([rows,guest,sequence]))).toString('base64'));
