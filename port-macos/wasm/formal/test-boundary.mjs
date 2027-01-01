// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop} from '../loops.mjs';
import {Worker} from 'node:worker_threads';
import {once} from 'node:events';
import {packageProgram,execute,snapshot,restorePages,transferVector} from '../host.mjs';

const runtime=readFileSync(new URL('../.build/vm.wasm',import.meta.url));
const base=0x400000, ctx=0x200000;

// A linked ABI fixture. The signed B at 332 transfers to 128. X3 is the
// trip count, X1 the payload. Write its low byte then return it through exit.
function image(n) {
  const elf=Buffer.alloc(512);
  const put=(at,x)=>elf.writeUInt32LE(x>>>0,at);
  put(0,0x464c457f); put(16,0xb70003); put(24,256); put(32,64);
  put(4,0x010102); put(20,1); put(52,64+56*65536);
  put(56,1); put(64,1); put(68,5); put(96,512); put(104,512);
  put(328,0x1000005c); put(332,0x17ffffcd);
  const code=[0xd2800020,0xd2800027,0x100007c6,0xd2800022,0xd2800003+n*32,0xd2800001,
    0x91000421,0xd1000463,0xb5ffffc3,0x390000c1,0xd63f0380,0x91000027,0xd2801ce0,0xd63f0380];
  code.forEach((x,i)=>put(128+4*i,x));
  return elf;
}
test('signed entry, countdown trace, byte output, exit and exact budget',()=>{
  for(const n of [1,255,256,1023,1024,1025,4097,65535]) {
    const vm=new WebAssembly.Module(packageProgram(runtime,image(n)));
    const invoke=(fast,instructions,maxOutput=1)=>{
      const output=[],stats={compiled:0,entries:0,instructions:0};
      const code=execute(vm,null,['main'],new Map(),Buffer.alloc(0),{
        fast,instructions,maxOutput,stats,writeOutput:(fd,b)=>output.push([fd,...b])});
      assert.equal(code,n%256);
      assert.deepEqual(output,[[1,n%256]]);
      if(fast && n>4096) assert.ok(stats.instructions>0);
      if(!fast) assert.equal(stats.instructions,0);
    };
    for(const fast of [false,true]) {
      const budget=BigInt(11+3*n);
      invoke(fast,budget);
      assert.throws(()=>invoke(fast,budget-1n),/instruction budget/);
      assert.throws(()=>invoke(fast,budget,0),/output limit/);
    }
  }
});

test('literal addresses keep bit 27 across the signed i32.const boundary',()=>{
  const {memory,run}=new WebAssembly.Instance(new WebAssembly.Module(runtime),{
    env:{fault:assert.fail,syscall:assert.fail}}).exports;
  memory.grow(1);
  const mem=Buffer.from(memory.buffer);
  for(const at of [2**27-4,2**27,2**27+4]) {
    const pc=at-8;
    mem.writeUInt32LE(0x98000040,pc);
    mem.writeUInt32LE(0x17ffffff,pc+4);
    mem.writeUInt32LE(0x80000001,at);
    mem.writeBigUInt64LE(BigInt(pc),ctx+776);
    assert.equal(run(0,0,2n,0,3),1);
    assert.equal(mem.readBigInt64LE(ctx),-2147483647n);
    mem.writeBigInt64LE(0n,ctx);
    const trace=compileLoop(memory,[pc,pc+4]);
    assert.equal(trace(2n),0n);
    assert.equal(mem.readBigInt64LE(ctx),-2147483647n);
  }
});

test('decline missing segment bytes, truncated headers and invalid entry targets',()=>{
  const gap=image(1);
  // Keep the headers backed and the first segment non-executable.
  gap.writeUInt16LE(2,56);
  gap.writeUInt32LE(4,68);
  gap.writeBigUInt64LE(256n,96);
  gap.writeBigUInt64LE(256n,104);
  gap.fill(0,120,176);
  for(const [at,x] of [[120,1],[124,5],[128,256],[136,256],[152,256],[160,256]])
    gap.writeUInt32LE(x,at);
  assert.throws(()=>packageProgram(runtime,gap),/target outside loaded image/);
  for(const [at,x] of [[96,513],[104,511],[96,332],[332,0x17ffffac],[332,0x1400002d]]) {
    const elf=image(1);
    elf.writeUInt32LE(x,at);
    assert.throws(()=>packageProgram(runtime,elf),/layout|outside loaded image/);
  }
});

// Independently encode a complete loop module, including the register
// transfer, head guard, arithmetic fragments, backedge charge and writeback.
function reference(words) {
  const encode=(v,signed=false)=>{
    let n=BigInt(v);
    const out=[];
    do {
      const b=Number(n&127n);
      n>>=7n;
      if((n===0n && (!signed || b<64)) || (signed && n===-1n && b>=64)) return [...out,b];
      out.push(b+128);
    } while(true);
  };
  const size=bytes=>[...encode(bytes.length),...bytes];
  const address=off=>[65,...encode(ctx+off,true)];
  const constant=n=>[66,...encode(n,true)];
  const regs=Array.from({length:31},(_,i)=>i);
  const cost=constant(words.length+1);
  const body=[1,37,126,...regs.flatMap(i=>[...address(i*8),41,3,0,33,i+1]),
    ...address(768),53,2,0,33,32,...constant(base),33,37,
    2,64,3,64,32,0,...cost,84,13,1];
  for(const w of words) {
    const d=w%32,n=Math.floor(w/32)%32;
    const amount=Math.floor(w/1024)%4096*(Math.floor(w/4194304)%2 ? 4096 : 1);
    if(d!==31) body.push(...(n===31?[66,0]:[32,n+1]),...constant(amount),
      Math.floor(w/1073741824)%2?125:124,33,d+1);
  }
  body.push(32,0,...cost,125,33,0,12,0,11,11,
    ...regs.flatMap(i=>[...address(i*8),32,i+1,55,3,0]),
    ...address(768),32,32,62,2,0,...address(776),32,37,55,3,0,32,0,11);
  return Uint8Array.from([0,97,115,109,1,0,0,0,1,6,1,96,1,126,1,126,
    2,8,1,1,101,1,109,2,0,0,3,2,1,0,7,5,1,1,102,0,0,10,...size([1,...size(body)])]);
}

test('complete arithmetic trace bytes and interpreter state agree across register pairs',()=>{
  const {memory,run}=new WebAssembly.Instance(new WebAssembly.Module(runtime),{
    env:{fault:assert.fail,syscall:assert.fail}}).exports;
  const mem=Buffer.from(memory.buffer);
  let traces=0;
  for(const op of [0x91000000,0x91400000,0xd1000000,0xd1400000]) {
    const cases=[];
    for(let n=0;n<32;n++) for(let d=0;d<32;d++) {
      const imm=[0,1,63,64,127,128,2047,4095][(n+d)%8];
      cases.push(op+imm*1024+n*32+d);
    }
    for(let i=0;i<cases.length;i+=127) {
      const words=cases.slice(i,i+127);
      const block=[...words,0x18000000-words.length];
      const path=block.map((w,k)=>{mem.writeUInt32LE(w,base+k*4);return base+k*4;});
      assert.deepEqual(emitLoop(memory,path).bytes,reference(words));
      const compiled=compileLoop(memory,path);
      mem.fill(0,ctx,ctx+792);
      for(let k=0;k<31;k++) mem.writeBigUInt64LE((1n<<64n)-BigInt(k+1),ctx+k*8);
      mem.writeBigUInt64LE(BigInt(base),ctx+776);
      mem.writeUInt32LE(13,ctx+768);
      const initial=Buffer.from(mem.subarray(ctx,ctx+792));
      const count=BigInt(path.length*3);
      assert.equal(run(0,0,count,0,3),1);
      const expected=Buffer.from(mem.subarray(ctx,ctx+784));
      initial.copy(mem,ctx);
      assert.equal(compiled(count+1n),1n);
      assert.deepEqual(mem.subarray(ctx,ctx+784),expected);
      traces++;
    }
  }
  assert.equal(traces,36);
});

test('compiler snapshots keep sparse guest pages isolated across edits',()=>{
  const page=65536;
  for(const active of [[],[0],[0,1,2,3,4],[1,3],[4],[0,4]]) {
    const src=Buffer.alloc(ctx+5*page);
    src.fill(93,0,ctx);
    for(const i of active) {
      src[ctx+i*page]=i+1;
      src[ctx+(i+1)*page-1]=255-i;
    }
    const saved=snapshot(src);
    assert.deepEqual(saved.map(([at])=>at),active.map(i=>ctx+i*page));
    const guest=Buffer.from(src.subarray(ctx));
    src.fill(22);
    const dst=Buffer.alloc(src.length);
    dst.fill(31,0,ctx);
    for(let edit=0;edit<3;edit++) {
      dst.fill(0,ctx);
      restorePages(dst,saved);
      assert.deepEqual(dst.subarray(ctx),guest);
      assert.equal(dst[ctx-1],31);
      dst.fill(5,ctx);
    }
  }
});

// Consume an input word through readv, load its signed low part on every
// loop turn, and write all eight result bytes via two unaligned iovecs.
// Checking only exit status would miss every sign-extension error.
function transfer(op,fd,n) {
  const elf=image(n);
  const mov=(r,x)=>0xd2800000+x*32+r;
  const adr=(r,target,at)=>0x10000000+(target-at)*8+r;
  const call=0xd63f0380;
  const code=[
    mov(0,19),mov(7,0),adr(6,352,136),mov(2,2),call,
    adr(5,448,148),mov(3,n),
    op+5*32+1,0xd1000463,0xb5ffffc3, // signed load X1/W1, decrement, CBNZ -8
    0xf90000a1,mov(0,20),mov(7,fd),call,
    0x91000027,mov(0,231),call,
  ];
  code.forEach((x,i)=>elf.writeUInt32LE(x,128+4*i));
  [base+448,3,base+451,5].forEach((x,i)=>elf.writeBigUInt64LE(BigInt(x),352+8*i));
  return new WebAssembly.Module(packageProgram(runtime,elf));
}

test('signed loads survive readv, JIT handoff, STR, writev and process exit',()=>{
  const n=8193, budget=BigInt(14+3*n);
  for(const [op,width,dest] of [[0x39800000,8,64],[0x79800000,16,64],[0xb9800000,32,64],
      [0x39c00000,8,32],[0x79c00000,16,32]]) {
    const fd=dest===32?2:1, vm=transfer(op,fd,n);
    for(const fast of [false,true]) for(const value of [0x807f8081n,0x800080ffn,0x7f7f7f7fn]) {
      const input=Buffer.alloc(8), out=[], stats={compiled:0,entries:0,instructions:0};
      input.writeBigUInt64LE(value);
      const code=execute(vm,null,['main'],new Map(),input,{
        fast,instructions:budget,maxOutput:8,stats,
        writeOutput:(id,bytes)=>{assert.equal(id,fd);out.push(bytes);},
      });
      assert.deepEqual(out.map(x=>x.length),[3,5]);
      assert.equal(Buffer.concat(out).readBigUInt64LE(),BigInt.asUintN(dest,BigInt.asIntN(width,value)));
      assert.equal(code,Number(value&255n));
      assert.equal(stats.instructions>0,fast);
    }
  }
});

// Write the full syscall result to stdout, including negative errno. The
// guest also sends back the eight bytes at offset 448 for readv inspection.
function vector({vectors,input='',write=false,count=vectors.length,table=352,readInput,fast=true}) {
  const elf=image(1), mov=(r,x)=>0xd2800000+x*32+r, call=0xd63f0380;
  const adr=(r,target,at)=>0x10000000+(target-at)*8+r;
  const code=[mov(0,write?20:19),mov(7,write?2:0),adr(6,table,136),mov(2,count),call,
    adr(6,440,148),0xf90000c0,mov(0,1),mov(7,1),mov(2,16),call,mov(7,0),mov(0,231),call];
  code.forEach((x,i)=>elf.writeUInt32LE(x,128+4*i));
  vectors.forEach(([p,len],i)=>{
    elf.writeBigUInt64LE(BigInt(p),352+i*16);
    elf.writeBigUInt64LE(BigInt(len),360+i*16);
  });
  elf.write('abcdefgh',448);
  const output=[[],[],[]];
  const vm=new WebAssembly.Module(packageProgram(runtime,elf));
  const status=execute(vm,null,['main'],new Map(),Buffer.from(input),{
    fast,readInput,writeOutput:(fd,b)=>output[fd].push(b),
  });
  assert.equal(status,0);
  const reply=Buffer.concat(output[1]);
  assert.equal(reply.length,16);
  return [Number(reply.readBigInt64LE()),reply.subarray(8).toString(),Buffer.concat(output[2]).toString()];
}

test('readv snapshots the entire table before a destination overwrites a later descriptor',()=>{
  for(const fast of [true,false]) {
    const vectors=[[base+368,8],[base+448,4]];
    assert.deepEqual(vector({vectors,input:'12345678WXYZ',fast}),[12,'WXYZefgh','']);
  }
});

test('vector I/O preserves partial counts, empty entries, EOF and first error',()=>{
  const a=base+448, bad=1n<<40n;
  for(const fast of [true,false]) {
    const run=(vectors,write=false,input='')=>vector({vectors,write,input,fast});
    assert.deepEqual(run([[a,3],[a+3,5]],false,'HELLO'),[5,'HELLOfgh','']);
    assert.deepEqual(run([[a,3],[a+3,5]],false,''),[0,'abcdefgh','']);
    assert.deepEqual(run([[a,3],[bad,1],[a,1]],true),[3,'abcdefgh','abc']);
    assert.deepEqual(run([[bad,1],[a,1]],true),[-14,'abcdefgh','']);
    assert.deepEqual(run([[a,3],[bad,1]],false,'HELLO'),[3,'HELdefgh','']);
    assert.deepEqual(run([[bad,0],[a,2],[a+5,3]],true),[5,'abcdefgh','abfgh']);
    assert.deepEqual(vector({vectors:[],count:1025,fast}),[-22,'abcdefgh','']);
    assert.deepEqual(vector({vectors:[],count:0,fast}),[0,'abcdefgh','']);
  }
});

test('a live input readv stops immediately after progress',()=>{
  let calls=0;
  const readInput=bytes=>{calls++;bytes.fill(90);return bytes.length;};
  assert.deepEqual(vector({vectors:[[0,0],[base+448,3],[base+451,5]],readInput}),[3,'ZZZdefgh','']);
  assert.equal(calls,1);
});

test('a full first TCP slice returns in time to echo before the next read', {timeout:15000},async t=>{
  const peer=new Worker(new URL('peer.mjs',import.meta.url));
  t.after(()=>peer.terminate());
  const [port]=await once(peer,'message');
  const echo=once(peer,'message');
  const elf=image(1), mov=(r,x)=>0xd2800000+x*32+r, call=0xd63f0380;
  const adr=(r,target,at)=>0x10000000+(target-at)*8+r;
  const code=[
    mov(0,257),adr(6,400,132),mov(2,2),call,0x91000007, // openat, save fd in X7
    mov(0,19),adr(6,352,152),mov(2,2),call, // readv
    0x91000002,mov(0,1),adr(6,448,172),call, // write the returned length
    0x91000007,mov(0,231),call,
  ];
  code.forEach((x,i)=>elf.writeUInt32LE(x,128+4*i));
  elf.write('/net/echo\0',400);
  [base+448,1,base+449,1].forEach((x,i)=>elf.writeBigUInt64LE(BigInt(x),352+8*i));
  const vm=new WebAssembly.Module(packageProgram(runtime,elf));
  const status=execute(vm,null,['main'],new Map(),Buffer.alloc(0),{tcp:{echo:{host:'127.0.0.1',port}}});
  assert.equal(status,1);
  assert.deepEqual(await echo,['Z']);
});

test('vector bounds, short transfers and errors match a prefix oracle',()=>{
  const mem=Buffer.alloc(16*1024);
  assert.equal(transferVector(mem,1,1024,false,assert.fail),-14);
  assert.equal(transferVector(mem,0,-1,false,assert.fail),-22);
  assert.equal(transferVector(mem,0,1024,false,assert.fail),0);
  let seed=83406;
  const next=()=>seed=(Math.imul(1664525,seed)+1013904223)>>>0;
  for(let round=0;round<4096;round++) {
    const live=Boolean(next()>>>31);
    const entries=Array.from({length:next()>>>27},(_,i)=>{
      const size=next()>>>28;
      const kind=next()>>>29;
      const result=kind===0?-9:kind===1?size>>>1:size;
      mem.writeBigUInt64LE(BigInt(1024+i),i*16);
      mem.writeBigUInt64LE(BigInt(size),i*16+8);
      return {p:1024+i,size,result};
    });
    const active=entries.filter(e=>e.size);
    const stop=active.findIndex(e=>live || e.result!==e.size);
    const prefix=stop<0?active:active.slice(0,stop+1);
    const expected=prefix.reduce((sum,e)=>sum+Math.max(0,e.result),0) || prefix[0]?.result || 0;
    const calls=[];
    const actual=transferVector(mem,0,entries.length,live,(p,len)=>{
      calls.push([p,len]);
      return entries[p-1024].result;
    });
    assert.equal(actual,expected);
    assert.deepEqual(calls,prefix.map(e=>[e.p,e.size]));
  }
  mem.writeBigUInt64LE(1n,8);
  for(const result of [2,NaN,1.5]) assert.throws(()=>transferVector(mem,0,1,false,()=>result),/invalid I\/O count/);
});
