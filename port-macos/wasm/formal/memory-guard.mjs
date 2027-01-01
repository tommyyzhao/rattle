// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {deflateRawSync} from 'node:zlib';
import {emitLoop} from '../loops.mjs';
import {readTrace} from '../trace-reader.mjs';

const memory=new WebAssembly.Memory({initial:80});
const base=0x480000, mem=Buffer.from(memory.buffer), rows=[];
for(const j of [0,1,63,64,127,128,510]) {
  const path=Array.from({length:j+2},(_,i)=>base+4*i);
  for(const p of path) mem.writeUInt32LE(0xd503201f,p);
  mem.writeUInt32LE(0x14000000+((-(j+1))&0x3ffffff),path.at(-1));
  for(let size=0;size<4;size++) for(let kind=0;kind<4;kind++) {
    if(kind>=2 && size+kind>4) continue;
    mem.writeUInt32LE(0x39000020+size*2**30+kind*2**22,path[j]);
    const {bytes,words}=emitLoop(memory,path);
    assert.ok(WebAssembly.validate(bytes));
    const spans=readTrace(path,words,bytes,mem.length);
    assert.ok(spans);
    const slice=Buffer.from(bytes.subarray(spans[j],spans[j+1]));
    const before=Buffer.from([32,2,66,0,124,33,36]);
    assert.deepEqual(slice.subarray(0,before.length),before);
    const end=slice.lastIndexOf(Buffer.from([32,36,167]));
    assert.ok(end>before.length);
    const guard=slice.subarray(before.length,end);
    rows.push(guard.toString('hex'));
    // Replace unsigned i64.lt_u with signed lt_s without changing types.
    const wrong=bytes.slice();
    const at=spans[j]+before.length+7;
    assert.equal(wrong[at],84);
    wrong[at]=83;
    assert.ok(WebAssembly.validate(wrong));
    assert.equal(readTrace(path,words,wrong,mem.length),undefined);
  }
}
assert.equal(rows.length,91);
console.log(deflateRawSync(Buffer.from(JSON.stringify(rows))).toString('base64'));
