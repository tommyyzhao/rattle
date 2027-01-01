// SPDX-License-Identifier: Apache-2.0
// Exercise the real mode 1 save and mode 2 replay, including a consumed
// descriptor, a mapping and a source operation which must run exactly once.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {execute,replayableCall} from '../host.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('../.build/vm.wasm',import.meta.url)));
const base=0x400000, ctx=0x200000, sp=base+65536+(64<<20), target=sp+(1<<20);
function fixture(op,flags=0,keepOpen=false,prefix=[]) {
  const image=Buffer.alloc(1024);
  for(const [offset,value] of [[0,0x464c457f],[4,0x010102],[16,0xb70003],[20,1],[24,256],
    [32,64],[52,64+56*65536],[56,1],[64,1],[68,5],[96,1024],[104,1024],
    [328,0x1000005c],[332,0x14000001]]) image.writeUInt32LE(value,offset);
  image.write('/core.rti\0',768);
  image.write('/src/main.rt\0',800);
  const code=[], pc=()=>336+code.length*4;
  const mov=(r,x)=>code.push(0xd2800000+32*x+r);
  const copy=(r,x)=>code.push(0x91000000+32*x+r);
  const call=()=>code.push(0xd63f0380);
  const path=p=>code.push(0x10000006+(p-pc())*8);
  path(768); mov(0,257); call(); // open immutable library as fd 3
  if(!keepOpen) { copy(7,0); mov(0,3); call(); }
  mov(6,4096); mov(10,32); mov(0,9); call(); // anonymous mmap
  copy(12,0);
  for(const n of prefix) {
    mov(7,0); copy(6,12); mov(2,1); mov(10,0); mov(0,n); call();
  }
  mov(7,0); path(800);
  if(op===262) copy(2,12); else mov(2,flags);
  copy(8,12); mov(0,op);
  const index=code.length, here=base+pc();
  call();
  copy(11,0);
  code.push(0xf9000000+32*1024+12*32+30); // STR X30,[X12,#256]
  if(op===257) {
    copy(7,0); copy(6,12); mov(2,8); mov(0,0); call();
  }
  mov(7,1); copy(6,12); mov(2,264); mov(0,1); call();
  copy(7,11); mov(0,231); call();
  code.forEach((w,j)=>image.writeUInt32LE(w,336+4*j));
  return {image,index,here,budget:BigInt(code.length)};
}

for(const op of [257,262,332]) {
  const {image,index,here,budget}=fixture(op), left=budget-BigInt(index);
  const checkpoint={};
  function run(source,save,instructions=budget) {
    const files=new Map([['/core.rti',Buffer.from('kit')]]);
    if(source!==null) files.set('/src/main.rt',Buffer.from(source));
    const output=[];
    const code=execute(vm,image,['front'],files,Buffer.alloc(0),{checkpoint:save,instructions,
      writeOutput:(fd,b)=>{assert.equal(fd,1);output.push(Buffer.from(b));}});
    const bytes=Buffer.concat(output);
    assert.equal(bytes.length,264);
    assert.equal(bytes.readBigUInt64LE(256),BigInt(here+4));
    assert.equal(code,source===null?254:op===257?4:0);
    if(op===257) assert.deepEqual(bytes.subarray(0,8),Buffer.from(source??'\0'.repeat(8)));
    else assert.equal(bytes.readBigUInt64LE(op===262?48:40),BigInt(source?.length??0));
    return bytes;
  }
  run('original',checkpoint);
  const {saved}=checkpoint;
  assert.equal(saved.fd,4);
  assert.equal(saved.next,target+4096);
  const page=saved.pages.find(([at])=>at===ctx)[1];
  assert.equal(page.readBigUInt64LE(776),BigInt(here));
  assert.equal(page.readBigUInt64LE(784),left);
  assert.equal(page.readBigUInt64LE(0),BigInt(op));
  assert.equal(page.readBigUInt64LE(48),BigInt(base+800));
  const frozen=structuredClone(saved.pages);
  for(const source of [op===257?'new text':'longer source',null,'original']) {
    const cold=run(source,undefined);
    assert.deepEqual(run(source,checkpoint,left),cold);
    assert.deepEqual(run(source,checkpoint,budget),cold);
    assert.deepEqual(structuredClone(saved.pages),frozen);
  }
  assert.throws(()=>run('original',checkpoint,left-1n),/instruction budget/);
  const fields=[0,7,6,2,10,8,9,12,30,31,97,98].map(i=>Number(page.readBigUInt64LE(8*i)));
  console.log(JSON.stringify({op,index,budget:Number(budget),fields,context:page.subarray(0,792).toString("hex"),instruction:image.readUInt32LE(here-base),fd:saved.fd,next:saved.next}));
}

// A live descriptor cannot be reconstructed from the counter. A write,
// create or truncate attempt also disqualifies this compiler prefix.
for(const flags of [0,1,2,64,512]) {
  const {image,budget}=fixture(257,flags,flags===0);
  const checkpoint={};
  const files=new Map([['/core.rti',Buffer.from('kit')],['/src/main.rt',Buffer.from('original')]]);
  const status=execute(vm,image,['front'],files,Buffer.alloc(0),
    {checkpoint,instructions:budget,writeOutput:()=>{}});
  assert.equal(status,flags===0?4:243);
  assert.equal(checkpoint.saved,undefined);
}

// A clock read and a positional stdin read both leave the descriptor
// cursor at zero. Neither observation can be recovered from saved pages.
for(const n of [228,17,0]) {
  const {image,budget}=fixture(257,0,false,[n]);
  const checkpoint={};
  const files=new Map([['/core.rti',Buffer.from('kit')],['/src/main.rt',Buffer.from('original')]]);
  const status=execute(vm,image,['front'],files,Buffer.from('x'),
    {checkpoint,instructions:budget,writeOutput:()=>{}});
  assert.equal(status,4);
  assert.ok(!checkpoint.saved,'checkpoint taken after syscall '+n);
}

// Pass the actual allow lists to Lean, including unspecialized syscall
// numbers, standard descriptors, library descriptors and open flags.
const range=n=>Array.from({length:n},(_,i)=>i);
const calls=[0,3].map(fd=>range(512).filter(n=>replayableCall(n,fd,0)));
const flags=range(1024).filter(c=>replayableCall(257,3,c));
console.log(JSON.stringify([...calls,flags]));
