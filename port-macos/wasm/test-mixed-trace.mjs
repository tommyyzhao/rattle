// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop} from './loops.mjs';
import {readTrace} from './trace-reader.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
const mem=Buffer.from(memory.buffer), base=0x480000;
const state=mem.subarray(0x200000,0x200000+792);
const getPC=()=>Number(state.readBigUInt64LE(776));

function program(words,indices=words.map((_,i)=>i)) {
  words.forEach((w,j)=>mem.writeUInt32LE(w,base+4*j));
  const path=indices.map(i=>base+4*i), n=BigInt(path.length);
  const raw=new WebAssembly.Instance(new WebAssembly.Module(emitLoop(memory,path).bytes),
    {e:{m:memory}}).exports.f;
  const compiled=compileLoop(memory,path);
  return (x,flags,grant)=>{
    const initial=Buffer.alloc(792);
    for(const [r,value] of [x,1n,11n,5n].entries()) initial.writeBigUInt64LE(value,r*8);
    initial.writeUInt32LE(flags,768);
    initial.writeBigUInt64LE(BigInt(base),776);
    initial.writeBigUInt64LE(123n,784);
    initial.copy(state);
    // Discover the first divergent edge by executing exactly one guest
    // instruction at a time, independent of the trace predicate and cost.
    let left=grant;
    outer: while(left>=n) {
      for(let i=0;i<path.length;i++) {
        assert.equal(getPC(),path[i]);
        assert.equal(run(0,0,1n,0,3),1);
        assert.equal(state.readBigUInt64LE(784),0n);
        left--;
        if(getPC()!==path[(i+1)%path.length]) break outer;
      }
    }
    const expected=Buffer.from(state);
    expected.writeBigUInt64LE(123n,784);
    for(const invoke of [raw,compiled]) {
      initial.copy(state);
      assert.equal(invoke(grant),left);
      assert.deepEqual(state,expected);
    }
    return {left,pc:getPC(),x:state.readBigUInt64LE(0),y:state.readBigUInt64LE(16)};
  };
}

test('the first divergent edge sees fresh operands and prevents later writes',()=>{
  const fall=program([0xcb010000,0xb4000060,0x8b030042,0x17fffffd]);
  assert.deepEqual(fall(3n,0,19n),{left:9n,pc:base+16,x:0n,y:21n});
  const taken=program([0xcb010000,0x35000040,0x8b030042,0xca020042,0x54ffff81],[0,1,3,4]);
  assert.deepEqual(taken(0x100000001n,0,12n),{left:10n,pc:base+8,x:0x100000000n,y:11n});
  const tail=program([0xb4000020,0xcb010000,0xb5ffffc0]);
  for(const grant of [0n,2n,3n,4n,8n,9n,10n,3071n,3072n,3073n,4097n])
    for(const x of [0n,1n,2n,3n,1025n]) tail(x,0,grant);
});

test('all flag values and conditions on both recorded successors',()=>{
  for(let c=0;c<16;c++) {
    const words=[0x8b030042,0x54000040+c,0x17fffffe,0x17fffffd];
    for(const next of [2,3]) {
      const check=program(words,[0,1,next]);
      for(let flags=0;flags<16;flags++) check(0n,flags,11n);
    }
  }
});

test('a branch may leave on either side of a signed LEB charge boundary',()=>{
  for(const j of [0,1,62,63,64,126,127,128,509,510]) {
    const words=[...Array(j).fill(0x8b030042),0xb4000040,0x14000000+0x4000000-j-1];
    const check=program(words);
    const cost=BigInt(words.length);
    assert.equal(check(0n,0,cost).left,1n);
    assert.equal(check(1n,0,cost*2n+1n).left,1n);
  }
});

function nzcv(op,a,b) {
  const signed=x=>BigInt.asIntN(64,x);
  const apply=(x,y)=>op==='add'?x+y:op==='sub'?x-y:x&y;
  const wide=apply(a,b), result=BigInt.asUintN(64,wide);
  const overflow=op!=='and' && apply(signed(a),signed(b))!==signed(result);
  const carry=op==='add'?wide>=1n<<64n:op==='sub' && a>=b;
  return {result,bits:8*Number(signed(result)<0n)+4*Number(result===0n)+
    2*Number(carry)+Number(overflow)};
}

test('ADDS, SUBS and ANDS feed every B.cond with fresh flags, including discarded results',()=>{
  const sign=1n<<63n;
  const edges=[0n,1n,2n,sign-1n,sign,sign+1n,2n*sign-1n];
  for(const [baseWord,op] of [[0xab010000,'add'],[0xeb010000,'sub'],[0xea010000,'and']]) {
    for(const d of [0,1,31]) for(let c=0;c<16;c++) {
      const check=program([baseWord+d,0x54000040+c,0x17fffffe]);
      for(const x of edges) {
        const {result,bits}=nzcv(op,x,1n);
        const out=check(x,bits^15,3n);
        assert.equal(state.readUInt32LE(768),bits);
        assert.equal(out.x,d===0?result:x);
        assert.equal(state.readBigUInt64LE(8),d===1?result:1n);
      }
    }
  }
});

test('immediate shifts, carry, overflow and countdown through the chunk boundary',()=>{
  for(const shift of [0,12]) for(const n of [0,1,63,64,4095]) {
    for(const [word,op] of [[0xb1000000,'add'],[0xf1000000,'sub']]) {
      const check=program([word+(shift?1<<22:0)+1024*n,0x54ffffe1]);
      for(const x of [0n,1n,1n<<63n,(1n<<63n)-1n,(1n<<64n)-1n]) {
        const {result,bits}=nzcv(op,x,BigInt(n)<<BigInt(shift));
        assert.equal(check(x,bits^15,2n).x,result);
        assert.equal(state.readUInt32LE(768),bits);
      }
    }
  }
  const countdown=program([0xf1000400,0x54ffffe1]);
  for(const x of [1n,1023n,1024n,1025n]) {
    const out=countdown(x,15,4097n);
    assert.equal(out.left,4097n-2n*x);
    assert.equal(out.pc,base+8);
    assert.equal(out.x,0n);
    assert.equal(state.readUInt32LE(768),6);
  }
});

test('a later flag writer supersedes the first even when both discard results',()=>{
  const check=program([0xeb00001f,0xea00001f,0x54ffffc0]);
  for(const x of [0n,1n,1n<<63n]) {
    const out=check(x,15,9n);
    assert.equal(out.left,x===0n?0n:6n);
    assert.equal(state.readUInt32LE(768),nzcv('and',x,x).bits);
  }
});

test('a valid wrong sign mask changes the branch and fails byte validation',()=>{
  const words=[0xf1000400,0x54ffffe4]; // SUBS X0,X0,#1 / B.mi head
  const path=words.map((w,i)=>{
    mem.writeUInt32LE(w,base+4*i);
    return base+4*i;
  });
  const {bytes}=emitLoop(memory,path);
  const altered=Buffer.from(bytes);
  const at=altered.indexOf(Buffer.from([32,35,66,60,136,66,8,131]));
  assert.ok(at>=0);
  altered[at+6]=4;
  assert.ok(WebAssembly.validate(altered));
  assert.equal(readTrace(path,words,altered),undefined);
  function execute(image) {
    state.fill(0);
    state.writeBigUInt64LE(BigInt(base),776);
    const {f}=new WebAssembly.Instance(new WebAssembly.Module(image),{e:{m:memory}}).exports;
    return [f(4n),getPC(),state.readUInt32LE(768)];
  }
  assert.deepEqual(execute(bytes),[0n,base,10]);
  assert.deepEqual(execute(altered),[2n,base+8,4]);
});
