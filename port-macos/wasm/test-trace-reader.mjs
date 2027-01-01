// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {readTrace} from './trace-reader.mjs';
import {emitLoop,checkTraceBranches} from './loops.mjs';

const memory=new WebAssembly.Memory({initial:80});
const view=Buffer.from(memory.buffer);
const base=0x480000;
function record(words) {
  const path=words.map((w,i)=>{
    view.writeUInt32LE(w,base+4*i);
    return base+4*i;
  });
  const emitted=emitLoop(memory,path);
  assert.ok(emitted,words.map(w=>w.toString(16)).join(' '));
  assert.ok(WebAssembly.validate(emitted.bytes));
  const offsets=readTrace(path,words,emitted.bytes,view.length);
  assert.deepEqual(offsets,emitted.offsets,words.map(w=>w.toString(16)).join(' '));
  return {path,...emitted};
}

test('every byte is consumed, including both frames and the return',()=>{
  const {path,words,bytes}=record([0x91000400,0xb5000040,0xf9400001,0xf9000001,0x17fffffc]);
  for(let i=0;i<bytes.length;i++) {
    const changed=Uint8Array.from(bytes);
    changed[i]^=1;
    assert.equal(readTrace(path,words,changed),undefined,'byte '+i);
    assert.equal(readTrace(path,words,bytes.subarray(0,i)),undefined,'end '+i);
  }
  const custom=Uint8Array.from([...bytes,0,1,0]);
  const padded=Uint8Array.from([...bytes.slice(0,39),bytes[39]|128,0,...bytes.slice(40)]);
  for(const altered of [custom,padded]) {
    assert.ok(WebAssembly.validate(altered));
    assert.equal(readTrace(path,words,altered),undefined);
  }
});

test('shifted diagnostics cannot mask a changed operation or an empty interval',()=>{
  const t=record([0x91000400,0xd503201f,0xb5000040,0x91000400,0x17fffffc]);
  const offsets=t.offsets.slice();
  assert.equal(offsets[1],offsets[2]);
  offsets[0]=offsets[3];
  assert.equal(checkTraceBranches(t.path,{...t,offsets}),false);
  t.bytes[t.offsets[0]+4]=125;
  assert.ok(WebAssembly.validate(t.bytes));
  assert.equal(readTrace(t.path,t.words,t.bytes),undefined);
  assert.equal(checkTraceBranches(t.path,{...t,offsets}),false);
});

test('literal reads must fit the actual memory, even for a discarded result',()=>{
  const t=record([0x9800005f,0x17ffffff]);
  assert.equal(readTrace(t.path,t.words,t.bytes,base+8),undefined);
  for(const pc of [NaN,Infinity,base+1,base-0x100000])
    assert.equal(readTrace([pc,base+4],t.words,t.bytes),undefined);
});

test('all immediate mask fields and long signed constants',()=>{
  for(let high=0;high<128;high++) {
    const words=[];
    for(let s=0;s<64;s++) {
      if (high<64 && s===63) continue;
      words.push(0xb2000000+high*65536+s*1024);
    }
    record([...words,0x14000000+0x4000000-words.length]);
  }
});

test('seeded operand variation across trace instruction families',()=>{
  let state=83410;
  function random(mask) {
    state=(Math.imul(1664525,state)+1013904223)>>>0;
    return state&mask;
  }
  for(let round=0;round<16;round++) {
    const words=[0xd2ffffff,0xf2fffffe,0x92fffffe,0x70000000,0xd51b4201,0xd53b4200];
    for(const w of [0x8b000000,0xab000000,0xcb000000,0xeb000000,0x8a000000,
        0xaa000000,0xca000000,0xea000000,0x9bc07c00,0x9ac00800,0x9ac00c00,
        0x9ac02000,0x9ac02400,0x9ac02800,0x9ac02c00,0x9a800000,0x9a800400])
      words.push(w+random(0x1f03ff));
    for(const w of [0x91000000,0xb1000000,0xd1000000,0xf1000000,0xb3400000,0xd3400000])
      words.push(w+random(0x3fffff));
    for(const w of [0x9b000000,0x9b008000]) words.push(w+random(0x1f7fff));
    for(const w of [0xf8000400,0xf8400c00,0x39800000,0x79c00000,0xb9800000])
      words.push(w+random(0x1ff1ff));
    for(const w of [0xd61f0000,0xd63f0000,0xd65f0000]) words.push(w+32*random(15));
    record([...words,0x94000000+0x4000000-words.length]);
  }
});
