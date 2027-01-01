// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {deflateRawSync} from 'node:zlib';
import {emitLoop,compileLoop} from '../loops.mjs';
import {readTrace} from '../trace-reader.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const pc=0x480000, ctx=0x200000, src=pc-0x30000, dst=pc+0x30000;
const programs=[
  [0xf8008420,0x389ff022,0x79000422,0x79400423,0xf90000c3,0xf94000c5],
  [0xf9400020,0xf9000040],
  [0xf8008420],
];
const modules=[];
for(const [index,body] of programs.entries()) {
  const words=[...body,0x14000000+(-body.length&0x3ffffff)];
  const n=words.length;
  let mem=Buffer.from(memory.buffer);
  assert.equal(mem.length,(2048+index)*65536);
  const path=words.map((w,j)=>{mem.writeUInt32LE(w,pc+4*j);return pc+4*j;});
  const {bytes}=emitLoop(memory,path);
  const spans=readTrace(path,words,bytes,mem.length);
  assert.ok(spans);
  const cuts=body.map((_,j)=>{
    const code=Buffer.from(bytes.subarray(spans[j],spans[j+1]));
    const a=code.indexOf(Buffer.from([33,36]))+2;
    const b=code.indexOf(Buffer.from([12,2,11]),a)+3;
    const c=code.indexOf(Buffer.from([32,36,167]),b)+3;
    assert.ok(a>2 && b>a+2 && c>b+2 && code.length>c);
    return [spans[j],a,b,c,spans[j+1]];
  });
  assert.equal(spans[n],spans[n-1]); // direct backedge, no fragment
  for(const [j,[start,,,tail]] of cuts.entries()) {
    const store=(words[j]>>>22&3)===0;
    for(const at of [start+1,start+tail+(store?4:2)]) {
      const wrong=bytes.slice();
      wrong[at]^=1;
      assert.ok(WebAssembly.validate(wrong));
      assert.equal(readTrace(path,words,wrong,mem.length),undefined);
    }
  }
  const observed=[];
  modules.push([Buffer.from(bytes).toString('hex'),cuts,observed]);
  const raw=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
  const compiled=compileLoop(memory,path);
  const savedCode=Buffer.from(mem.subarray(pc,pc+4*n));
  const reset=(base,target)=>{
    mem.fill(0,ctx,ctx+792);
    for(const [r,x] of [[0,0x83fedcba76543210n],[1,base],[2,target],[6,target]])
      mem.writeBigUInt64LE(BigInt(x),ctx+8*r);
    mem.writeUInt32LE(11,ctx+768);
    mem.writeBigUInt64LE(BigInt(pc),ctx+776);
    mem.writeBigUInt64LE(123n,ctx+784);
    mem.fill(0x77,src-16,pc);
    mem.fill(0x55,pc+4*n,dst+16);
  };
  function compare(base,target,grant,spent,report=false) {
    reset(base,target);
    if(spent) assert.equal(run(0,0,BigInt(spent),0,3),1);
    mem.writeBigUInt64LE(123n,ctx+784);
    const state=Buffer.from(mem.subarray(ctx,ctx+792));
    const data=Buffer.from(mem.subarray(src-16,dst+16));
    for(const invoke of [raw,compiled]) {
      reset(base,target);
      const left=invoke(BigInt(grant));
      assert.equal(left,BigInt(grant-spent));
      if(report && invoke===compiled)
        observed.push([left,...[ctx+776,...Array.from({length:7},(_,j)=>ctx+8*j),src+1,dst+1]
          .map(at=>mem.readBigUInt64LE(at))].map(String));
      assert.deepEqual(mem.subarray(ctx,ctx+792),state);
      assert.ok(mem.subarray(src-16,dst+16).equals(data));
      assert.ok(mem.subarray(pc,pc+4*n).equals(savedCode));
    }
  }
  compare(src+1,dst+1,3*n-1,2*n,true);
  if(index!==2) compare(src+1,pc+4*n-1,n*2,index===0?4:1,true);
  else compare(pc-15,dst+1,2*n,n,true);
  for(const grow of [false,true]) {
    if(grow) { memory.grow(1);mem=Buffer.from(memory.buffer); }
    for(const turns of [0,1,1023,1024,1025,2051]) {
      compare(src+1,dst+1,n*turns+n-1,n*turns);
      if(index!==1) {
        // The next eight-byte post-indexed store would touch the first word.
        compare(pc-7-8*turns,dst+1,n*(turns+1),n*turns);
      }
    }
    // A retry later in the first lap preserves the earlier effects.
    if(index!==2) compare(src+1,pc+4*n-1,n*2,index===0?4:1);
  }
}
console.log(deflateRawSync(Buffer.from(JSON.stringify(modules))).toString('base64'));
