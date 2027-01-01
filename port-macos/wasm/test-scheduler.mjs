// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {schedule} from './scheduler.mjs';

const ctx=0x200000, base=0x400000, stack=base+4096;
const runtime=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const call=0xd63f0380;
const mov=(d,n)=>0xd2800000+n*32+d;
function guest(words,fast) {
  const cpu=new WebAssembly.Instance(runtime,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
  new Uint32Array(cpu.memory.buffer,base,words.length).set(words);
  return schedule(cpu,base,stack,BigInt(words.length),fast);
}

test('thread exit preserves the low byte even when X7 is not a safe JS number',()=>{
  for(const fast of [false,true]) for(const status of [0,1,42,128,255]) {
    // MOVZ X7,status; MOVK X7,0x8000,LSL #48
    assert.equal(guest([mov(7,status),0xf2f00007,mov(0,60),call],fast),status);
  }
});

test('futex expected word ignores the high register half before conversion',()=>{
  for(const fast of [false,true]) {
    // The word at SP is zero. A mismatch must immediately return -EAGAIN.
    assert.equal(guest([mov(0,202),0xaa0403e7,mov(6,128),mov(2,1),0xf2f00002,call,
      0xaa0003e7,mov(0,60),call],fast),245);
  }
});

// Script the vm.rs handoff ABI. The scratch register X11 identifies a
// continuation. Clone must preserve the other registers and private stack.
function scripted(dispatch,budget=1000000n) {
  const memory=new WebAssembly.Memory({initial:70});
  const buf=Buffer.from(memory.buffer);
  const get=i=>buf.readBigInt64LE(ctx+8*i);
  const set=(i,v)=>buf.writeBigInt64LE(BigInt(v),ctx+8*i);
  function run(_start,_sp,gas,_hash,mode) {
    assert.equal(mode,3);
    const [continuation,n,a=0,b=0,c=0,d=0]=dispatch({tag:Number(get(11)),result:Number(get(0)),
      sp:Number(get(4)),gas,buf});
    set(11,continuation);
    for(const [i,v] of [[0,n],[7,a],[6,b],[2,c],[10,d]]) set(i,v);
    buf.writeBigUInt64LE(gas-1n,ctx+784);
    return 2;
  }
  return schedule({memory,context_size:()=>792,run},base,stack,budget,false);
}

test('clone, wait, address-selective FIFO wake, yield and exits conserve one budget',()=>{
  const order=[];
  const status=scripted(({tag,result,sp,gas})=>{
    order.push(tag);
    if(order.length>20) assert.fail('unexpected dispatch');
    if(tag===0) { assert.equal(gas,1000000n); return [1,56,0x50f00,stack+64]; }
    if(tag===1 || tag===2 || tag===3) {
      assert.equal(gas,65536n);
      if(result===0) {
        assert.equal(sp,stack+tag*64);
        return [tag+10,202,tag===2?stack+4:stack,128,0];
      }
      assert.equal(result,tag+1);
      assert.equal(sp,stack);
      if(tag<3) return [tag+1,56,0x50f00,stack+(tag+1)*64];
      return [4,202,stack,129,1];
    }
    if(tag>=11) { assert.equal(result,0); return [0,60,0]; }
    if(tag===4) { assert.equal(result,1); return [5,202,stack,129,99]; }
    if(tag===5) { assert.equal(result,1); return [6,202,stack+4,129,1]; }
    if(tag===6) { assert.equal(result,1); return [7,24]; }
    assert.equal(gas,1000000n-BigInt(order.length-1));
    return [0,60,37];
  });
  assert.equal(status,37);
  assert.deepEqual(order,[0,1,1,2,2,3,3,11,4,13,5,12,6,7]);
});

test('a zero deadline times out once and an invalid nanosecond value is rejected',()=>{
  const ts=stack+32;
  const code=scripted(({tag,result,buf})=>{
    if(tag===0) return [1,202,stack,128,0,ts];
    if(tag===1) {
      assert.equal(result,-110);
      buf.writeBigInt64LE(1000000000n,ts+8);
      return [2,202,stack,128,0,ts];
    }
    assert.equal(result,-22);
    return [0,60,0];
  },3n);
  assert.equal(code,0);
});

test('invalid remaining fuel is refused before any scheduling effect',()=>{
  for(const delta of [0n,1n]) {
    const memory=new WebAssembly.Memory({initial:70});
    const run=(_start,_sp,gas)=>{
      const mem=Buffer.from(memory.buffer);
      mem.writeBigUInt64LE(60n,ctx);
      mem.writeBigUInt64LE(gas+delta,ctx+784);
      return 2;
    };
    assert.throws(()=>schedule({memory,context_size:()=>792,run},base,stack,7n,true),
      /invalid interpreter fuel handoff/);
  }
});

test('an exhausted process never sleeps again after the final wait',()=>{
  assert.throws(()=>scripted(()=>[1,202,stack,128,0],1n),/instruction budget/);
});

test('64 threads, failed clone and stable wake selection against an array oracle',()=>{
  let seed=0x452e719;
  const next=()=>{seed^=seed<<13; seed^=seed>>>17; seed^=seed<<5; return seed>>>0;};
  let transfers=0;
  for(let round=0;round<16;round++) {
    const sleepers=Array.from({length:63},(_,i)=>({id:i+1,address:stack+(next()%4)*4}));
    const requests=Array.from({length:20},()=>[stack+(next()%4)*4,next()%8]);
    for(let i=0;i<4;i++) requests.push([stack+i*4,0x7fffffff]);
    const events=[];
    let waiting=sleepers;
    for(const [address,count] of requests) {
      const moved=waiting.filter(t=>t.address===address).slice(0,count);
      waiting=waiting.filter(t=>!moved.includes(t));
      events.push({address,count,moved:moved.map(t=>t.id)});
    }
    assert.equal(waiting.length,0);
    let active=[],seen=0,spawned=0,prior=0;
    const budget=300000n;
    let steps=0;
    const code=scripted(({sp,gas,result})=>{
      assert.ok(++steps<300);
      const id=(sp-stack)/64;
      if(id!==0) {
        if(active.length) {
          assert.equal(id,active.shift());
          assert.equal(result,0);
          seen++;
          return [0,60,0];
        }
        assert.equal(id,spawned);
        assert.equal(result,0);
        return [0,202,sleepers[id-1].address,128,0];
      }
      if(spawned<64) {
        if(spawned) assert.equal(result,spawned+1);
        return [0,56,0x50f00,stack+(++spawned)*64];
      }
      assert.equal(active.length,0);
      assert.equal(result,prior===0?-11:prior-1);
      if(!events.length) {
        assert.equal(seen,63);
        assert.equal(gas,budget-BigInt(steps-1));
        return [0,60,7];
      }
      const {address,count,moved}=events.shift();
      transfers++;
      active=moved;
      prior=moved.length+1;
      return [0,202,address,129,count];
    },budget);
    assert.equal(code,7);
  }
  assert.equal(transfers,384);
});

test('the interpreter consumes each exclusive reservation once across widths and handoffs',()=>{
  const {memory,run}=new WebAssembly.Instance(runtime,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
  const mem=Buffer.from(memory.buffer);
  const code=new Uint32Array(memory.buffer,base,8);
  const release=(size,rn=4,status=2)=>0x0800fc00+size*2**30+status*65536+rn*32+1;
  for(let size=0;size<4;size++) for(const mode of [3,4]) {
    for(const trial of ['match','address','width','clear','preempt','plain']) {
      const load=(trial==='plain'?0x08dffc80:0x085ffc80)+size*2**30;
      const store=release(trial==='width'?(size+1)%4:size,trial==='address'?5:4);
      code.set([load,trial==='clear'?0xd5033f5f:0xd503201f,store,release(size,4,3)]);
      mem.fill(0,ctx,ctx+792);
      mem.fill(0xa5,stack,stack+16);
      for(const [i,v] of [[1,0x0123456789abcdefn],[4,stack],[5,stack+8]])
        mem.writeBigUInt64LE(BigInt(v),ctx+i*8);
      mem.writeBigUInt64LE(BigInt(base),ctx+776);
      if(trial==='preempt') {
        assert.equal(run(0,0,1n,0,mode),1);
        assert.equal(run(0,0,3n,0,mode),1);
      } else assert.equal(run(0,0,4n,0,mode),1);
      const ok=trial==='match';
      const expected=Buffer.alloc(16,0xa5);
      if(ok) mem.copy(expected,0,ctx+8,ctx+8+(1<<size));
      assert.deepEqual(mem.subarray(stack,stack+16),expected,trial);
      assert.equal(mem.readBigUInt64LE(ctx+16),ok?0n:1n);
      assert.equal(mem.readBigUInt64LE(ctx+24),1n);
      assert.equal(mem.readBigUInt64LE(ctx),BigInt.asUintN(8<<size,0xa5a5a5a5a5a5a5a5n));
    }
  }
});

test('four guest threads increment one cell through forced preemption',()=>{
  const count=30001;
  const clone=[mov(0,56),mov(7,0x0f00),0xf2a000a7,0xaa0403e6,call];
  // All four stack registers carry the shared cell address. No stack
  // instructions occur. A failed STLXR retries without counting the turn.
  const words=[...clone,...clone,mov(3,count),0xc85ffc81,0x91000421,0xc802fc81,
    0x35ffffa2,0xd1000463,0xb5ffff63,mov(0,60),mov(7,0),call];
  for(const fast of [false,true]) {
    const cpu=new WebAssembly.Instance(runtime,{env:{fault:assert.fail,syscall:assert.fail}}).exports;
    new Uint32Array(cpu.memory.buffer,base,words.length).set(words);
    const stats={compiled:0,entries:0,instructions:0};
    assert.equal(schedule(cpu,base,stack,1000000n,fast,stats),0);
    assert.equal(Buffer.from(cpu.memory.buffer).readBigUInt64LE(stack),BigInt(count*4));
    assert.equal(stats.instructions,0,'exclusive operations must stay in the decoder');
  }
});

test('each interpreter event must match its mode, recorded length and fuel',()=>{
  for(const [mode,event,cost] of [
    [3,3,1],[3,1,1],[4,4,1],[4,0,1],[5,3,1],[5,5,1],[5,4,0],
    [5,516,513],[5,2,513],[5,1,513],[5,515,512]
  ]) {
    const memory=new WebAssembly.Memory({initial:70});
    const mem=Buffer.from(memory.buffer);
    let calls=0;
    const run=(_head,_sp,gas,_hash,m)=>{
      assert.ok(++calls<=2);
      const hot=mode===5 && calls===1;
      assert.equal(m,hot?4:mode);
      mem.writeBigUInt64LE(gas-BigInt(hot?1:cost),ctx+784);
      mem.writeBigUInt64LE(60n,ctx);
      return hot?3:event;
    };
    const budget=event===515?513n:1024n;
    assert.throws(()=>schedule({memory,context_size:()=>792,run},base,stack,budget,mode!==3),
      /invalid interpreter (event|fuel) handoff/,`mode=${mode} event=${event} cost=${cost}`);
  }
});

// Enumerate possible returns by instruction index, independently of the
// scheduler's guard. Compare a cut through each side of the recording cap.
test('suspension indices agree with the scheduler at recording boundaries',()=>{
  const memory=new WebAssembly.Memory({initial:70});
  const mem=Buffer.from(memory.buffer);
  const continued=Error('continued');
  let checks=0;
  for(const mode of [3,4,5]) for(const fuel of [1,2,511,512,513,514,1024]) {
    const allowed=new Set();
    const add=(event,left)=>allowed.add(event+','+left);
    for(let index=0;index<fuel;index++) {
      if(mode===5) {
        if(index>0) add(index+3,fuel-index);
        add(1,fuel-index);
        if(index===512) break;
      }
      add(2,fuel-index-1);
      if(mode===4) add(3,fuel-index-1);
    }
    if(mode!==5 || fuel<=512) add(1,0);
    for(const spent of new Set([0,1,2,510,511,512,513,fuel-1,fuel])) {
      if(spent>fuel) continue;
      const left=fuel-spent;
      for(const event of new Set([0,1,2,3,4,5,514,515,516,spent+2,spent+3,spent+4])) {
        let tested=false;
        function run(_head,_sp,gas,_hash,current) {
          if(tested) throw continued;
          if(mode===5 && current===4) {
            mem.writeBigUInt64LE(gas-1n,ctx+784);
            return 3;
          }
          assert.equal(current,mode);
          assert.equal(gas,BigInt(fuel));
          tested=true;
          mem.writeBigUInt64LE(BigInt(left),ctx+784);
          mem.writeBigUInt64LE(60n,ctx);
          return event;
        }
        let accepted;
        try {
          schedule({memory,context_size:()=>792,run},base,stack,BigInt(fuel+(mode===5)),mode!==3);
          accepted=true;
        } catch(e) {
          if(e===continued || e.message==='guest instruction budget exceeded') accepted=true;
          else if(/^invalid interpreter (event|fuel) handoff$/.test(e.message)) accepted=false;
          else throw e;
        }
        assert.ok(tested);
        assert.equal(accepted,allowed.has(event+','+left),JSON.stringify({mode,event,fuel,left}));
        checks++;
      }
    }
  }
  assert.ok(checks>1000);
});
