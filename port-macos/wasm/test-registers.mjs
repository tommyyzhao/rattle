// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop} from './loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), ctx=0x200000, pc=0x480000;
const u=x=>BigInt.asUintN(64,x), s=x=>BigInt.asIntN(64,x);
const div=(a,b)=>b===0n?0n:a/b;
const ops=[
  [0x9ac00800, div],
  [0x9ac00c00, (a,b)=>div(s(a),s(b))],
  [0x8b000000, (a,b)=>a+b], [0xcb000000, (a,b)=>a-b],
  [0x8a000000, (a,b)=>a&b], [0xaa000000, (a,b)=>a|b], [0xca000000, (a,b)=>a^b],
  [0x9b000000, (a,b,c)=>c+a*b], [0x9b008000, (a,b,c)=>c-a*b]
];
function load(words) {
  return [...words,0x14000000+((-words.length)&0x3ffffff)].map((w,j)=>{
    mem.writeUInt32LE(w,pc+4*j);
    return pc+4*j;
  });
}
function trace(program) {
  const path=load(program.map(([op,d,n,m,c=0])=>ops[op][0]+d+32*n+65536*m+1024*c));
  const jit=compileLoop(memory,path), cost=BigInt(path.length);
  assert.equal(typeof jit,'function');
  return (x,y,reps=1)=>{
    const regs=Array.from({length:31},(_,k)=>u([x,y,0n][k]??BigInt(k+4)));
    mem.fill(0,ctx,ctx+792);
    regs.forEach((r,i)=>mem.writeBigUInt64LE(r,ctx+i*8));
    mem.writeUInt32LE(13,ctx+768);
    mem.writeUInt32LE(pc,ctx+776);
    const before=Buffer.from(mem.subarray(ctx,ctx+792)), expected=Buffer.from(before);
    for(let j=0;j<reps;j++) for(const [op,d,n,m,c] of program)
      if(d!==31) regs[d]=u(ops[op][1](regs[n]??0n,regs[m]??0n,regs[c]??0n));
    regs.forEach((r,i)=>expected.writeBigUInt64LE(r,i*8));
    const fuel=cost*BigInt(reps);
    assert.equal(run(0,0,fuel,0,3),1);
    assert.deepEqual(mem.subarray(ctx,ctx+792),expected);
    before.copy(mem,ctx);
    assert.equal(jit(fuel),0n);
    assert.deepEqual(mem.subarray(ctx,ctx+792),expected);
  };
}

test('division, aliases, discarded destinations and native quotient/remainder sequence',()=>{
  const edge=[0n,1n,2n,-1n,-2n,1n<<63n,(1n<<63n)-1n,1n<<32n,-(1n<<32n)];
  const programs=[[[0,16,0,1],[8,2,16,1,0],[5,0,31,16]]];
  for(const op of [0,1]) for(const [d,n,m] of [[0,0,1],[1,0,1],[31,0,1],[3,31,1],[4,0,31],[30,0,0]])
    programs.push([[op,d,n,m]]);
  for(const program of programs) {
    const check=trace(program);
    for(const a of edge) for(const b of edge) check(a,b);
  }
});

test('seeded mixed register traces across loop iterations',()=>{
  let seed=83405;
  const next=n=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)>>>8)%n;
  for(let i=0;i<64;i++) {
    const check=trace(Array.from({length:37},()=>{
      const op=next(ops.length);
      return [op,next(32),next(32),next(32),op>=7?next(32):0];
    }));
    check(BigInt(next(65536))<<51n,-BigInt(next(65536)),i===0?1025:3);
  }
});

test('exact guarded byte fragments and a valid signedness mutation',()=>{
  for(const signed of [false,true]) {
    const {bytes}=emitLoop(memory,load([signed?0x9ac10c02:0x9ac10802]));
    const op=signed?[32,2,66,127,81,4,126,66,0,32,1,125,5,32,1,32,2,127,11]:[32,1,32,2,128];
    const fragment=Buffer.from([32,2,80,4,126,66,0,5,...op,11,33,3]);
    const start=Buffer.from(bytes).indexOf(fragment);
    assert.ok(start>=0);
    if(signed) continue;
    const runModule=code=>{
      mem.writeBigUInt64LE(u(-1n),ctx);
      mem.writeBigUInt64LE(2n,ctx+8);
      new WebAssembly.Instance(new WebAssembly.Module(code),{e:{m:memory}}).exports.f(2n);
      return mem.readBigUInt64LE(ctx+16);
    };
    assert.equal(runModule(bytes),u(-1n)/2n);
    bytes[start+12]=127;
    assert.ok(WebAssembly.validate(bytes));
    assert.equal(runModule(bytes),0n);
  }
  for(const word of [0x9ac00402,0x9ac01002,0x9ae10802]) assert.equal(emitLoop(memory,load([word])),undefined);
});

test('the kernel-checked byte sequence replaces exactly the NOP body',()=>{
  const model=readFileSync(new URL('./formal/Registers.lean',import.meta.url),'utf8');
  const sample=name=>JSON.parse(model.split('def sample'+name+' : List Nat := ')[1].split('\n')[0]);
  const words=sample('Words'), body=Buffer.from(sample('Bytes'));
  const emit=ws=>Buffer.from(emitLoop(memory,load(ws)).bytes);
  const bytes=emit(words), empty=emit(words.map(()=>0xd503201f));
  assert.ok(WebAssembly.validate(bytes));
  const start=bytes.indexOf(body);
  assert.ok(start>0);
  assert.equal(bytes.length,empty.length+body.length);
  // Compare the entire function after its length field, including the
  // fuel check, charge, back edge and all context stores.
  const locals=Buffer.from([1,37,126]);
  const prologue=empty.indexOf(locals);
  assert.ok(prologue>0 && prologue===bytes.indexOf(locals));
  assert.deepEqual(Buffer.concat([bytes.subarray(prologue,start),bytes.subarray(start+body.length)]),
    empty.subarray(prologue));
});
