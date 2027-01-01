// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {emitLoop,compileLoop,checkTraceBranches,checkedTraceReturn} from './loops.mjs';

const pc=0x480000,ctx=0x200000;
const memory=new WebAssembly.Memory({initial:80}), mem=Buffer.from(memory.buffer);
function put(words) {
  return words.map((w,i)=>{
    mem.writeUInt32LE(w,pc+4*i);
    return pc+4*i;
  });
}

test('an inverted earlier condition can hide behind a plausible final context',()=>{
  // A correct CBNZ exits at +8 with two units left. The mutated CBZ
  // continues, increments X1 and reaches the head on the last unit.
  const path=put([0xb5000040,0x91000421,0x17fffffe]);
  const good=emitLoop(memory,path);
  mem.writeUInt32LE(0xb4000040,pc);
  const bad=emitLoop(memory,path);
  mem.writeUInt32LE(good.words[0],pc);
  assert.ok(WebAssembly.validate(bad.bytes));
  const f=new WebAssembly.Instance(new WebAssembly.Module(bad.bytes),{e:{m:memory}}).exports.f;
  mem.fill(0,ctx,ctx+792);
  mem.writeBigUInt64LE(1n,ctx);
  const left=f(3n);
  assert.equal(left,0n);
  assert.equal(mem.readBigUInt64LE(ctx+8),1n);
  assert.ok(checkedTraceReturn(path,good.words,3n,left,mem,pc,pc+12));
  assert.equal(checkTraceBranches(path,{...bad,words:good.words}),false);
  mem.writeBigUInt64LE(0n,ctx+8);
  assert.equal(compileLoop(memory,path)(3n),2n);
  assert.equal(mem.readBigUInt64LE(ctx+8),0n);
});

test('every predicate form, orientation and encoded branch byte is checked',()=>{
  const predicates=Array.from({length:16},(_,c)=>0x54000000+c);
  for (const op of [0x34,0x35,0xb4,0xb5]) for (let r=0;r<32;r++)
    predicates.push(op*2**24+r);
  let cases=0;
  for(const w of predicates) for(const jump of [true,false]) {
    const path=put(jump?[0xd503201f,w+0xffffe0]:[w+64,0x17ffffff]);
    const image=emitLoop(memory,path);
    assert.ok(checkTraceBranches(path,image));
    const i=Number(jump);
    for(let j=image.offsets[i];j<image.offsets[i+1];j++) {
      image.bytes[j]^=1;
      assert.equal(checkTraceBranches(path,image),false);
      image.bytes[j]^=1;
    }
    cases++;
  }
  assert.equal(cases,288);
});

test('multibyte charges, guard, backedge, link and equal successors',()=>{
  for(const n of [2,63,64,127,128,255,256,511,512]) {
    const path=put([...Array(n-1).fill(0xd503201f),0x54000000+((1-n)&0x7ffff)*32]);
    const e=emitLoop(memory,path);
    assert.ok(checkTraceBranches(path,e));
    for(const at of [e.offsets[0]-1,e.offsets[n]-8,e.offsets[n]+3]) {
      e.bytes[at]^=1;
      assert.equal(checkTraceBranches(path,e),false);
      e.bytes[at]^=1;
    }
    const offsets=e.offsets.slice();
    offsets[n-1]++;
    assert.equal(checkTraceBranches(path,{...e,offsets}),false);
  }
  for(const w of [0x94000000,0x14000000,0x54000020,0xb5000020]) {
    const path=put(w===0x94000000 || w===0x14000000 ? [w] : [w,0x17ffffff]);
    const e=emitLoop(memory,path);
    assert.ok(checkTraceBranches(path,e));
    if (w===0x94000000) {
      e.bytes[e.offsets[0]+1]^=1;
      assert.equal(checkTraceBranches(path,e),false);
    } else assert.equal(e.offsets[0],e.offsets[1]);
  }
});
