// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {compileLoop,emitLoop,traceReturn,checkedTraceReturn} from './loops.mjs';
import {schedule} from './scheduler.mjs';

const base=0x480000, ctx=0x200000, nop=0xd503201f;
const memory=new WebAssembly.Memory({initial:80});
const mem=Buffer.from(memory.buffer);
function put(words) {
  return words.map((w,i)=>{
    mem.writeUInt32LE(w,base+4*i);
    return base+4*i;
  });
}

test('trace return agrees with enumeration of all legal stopping points',()=>{
  // Generate candidate outcomes forwards, never by dividing the charge.
  let checked=0;
  for (let n=1;n<=9;n++) {
    const words=Array.from({length:n},(_,i)=>[0xd61f0000,0xf9400021,0xb5000040,nop][i%4]);
    words[n-1]=0x54000001+((1-n)&0x7ffff)*32;
    const path=put(words);
    for (let grant=0;grant<=n*4+1;grant++) {
      let available=grant;
      const legal=new Set();
      while (available>=n) {
        for (let j=0;j<n;j++) {
          if (j===n-1) legal.add([available-n,base+4*n].join());
          else if (j%4<2) legal.add([available-j,path[j]].join());
          else if (j%4===2) legal.add([available-j-1,path[j]+8].join());
        }
        available-=n;
      }
      legal.add([available,base].join());
      for (let left=-1;left<=grant+1;left++) for (let i=-1;i<=n+1;i++) {
        const pc=base+4*i;
        assert.equal(traceReturn(path,words,BigInt(grant),BigInt(left),BigInt(pc)),
          legal.has([left,pc].join()),JSON.stringify({n,grant,left,pc}));
        checked++;
      }
    }
  }
  assert.ok(checked>20000);
});

test('a valid Wasm side exit with the wrong charge or PC fails the handoff',()=>{
  const path=put([0xb5000040,0x17ffffff]); // CBNZ X0,+8; B -4
  const {bytes,words}=emitLoop(memory,path);
  const sequence=Buffer.from([0x21,37,0x20,0,0x42,1,0x7d,0x21,0,0x0c,2]);
  const pos=Buffer.from(bytes).indexOf(sequence);
  assert.ok(pos>0);
  for (const offset of [null,pos+5,pos-4]) {
    const image=Buffer.from(bytes);
    if (offset!==null) image[offset]^=1;
    assert.ok(WebAssembly.validate(image));
    const f=new WebAssembly.Instance(new WebAssembly.Module(image),{e:{m:memory}}).exports.f;
    mem.writeBigUInt64LE(1n,ctx);
    const left=f(2048n);
    const pc=mem.readBigUInt64LE(ctx+776);
    assert.equal(traceReturn(path,words,2048n,left,pc),offset===null);
  }
});

test('cached traces keep a private path and recheck instruction bytes',()=>{
  const path=put([0x91000400,0x17ffffff]); // ADD X0,X0,1; B -4
  const compiled=compileLoop(memory,path);
  mem.writeBigUInt64LE(0n,ctx);
  mem.writeBigUInt64LE(BigInt(base),ctx+776);
  path.length=0;
  assert.equal(compiled(4097n),1n);
  assert.equal(mem.readBigUInt64LE(ctx),2048n);
  mem.writeUInt32LE(nop,base);
  assert.equal(compiled(2048n),2048n);
  assert.equal(mem.readBigUInt64LE(ctx),2048n);
});

test('scheduler declines a recording at a different entry or full-width resume PC',()=>{
  for (const [entry,resume] of [[base+4,base],[base,base+4],[base,base+2**32]]) {
    put([0x14000000,0x14000000]);
    let calls=0;
    const stop=Error('back in interpreter');
    const run=(_head,_sp,fuel,_hash,mode)=>{
      if (++calls===3) throw stop;
      assert.equal(mode,calls===1?4:5);
      mem.writeBigUInt64LE(fuel-1n,ctx+784);
      if (calls===1) return 3;
      mem.writeUInt32LE(entry,0x240000);
      mem.writeBigUInt64LE(BigInt(resume),ctx+776);
      return 4;
    };
    const stats={compiled:0,entries:0,instructions:0};
    assert.throws(()=>schedule({memory,context_size:()=>792,run},base,base+128,20n,true,stats),
      error=>error===stop);
    assert.equal(stats.compiled,0);
  }
});

test('plausible but inverted final branches fail on exits and complete turns',()=>{
  const check=(original,inverted,x,flags)=>{
    const path=put([original]);
    const good=emitLoop(memory,path);
    put([inverted]);
    const wrong=emitLoop(memory,path);
    put([original]);
    assert.ok(WebAssembly.validate(wrong.bytes));
    const outcomes=[];
    for (const image of [good,wrong]) {
      const f=new WebAssembly.Instance(new WebAssembly.Module(image.bytes),{e:{m:memory}}).exports.f;
      mem.fill(0,ctx,ctx+792);
      mem.writeBigUInt64LE(x,ctx);
      mem.writeUInt32LE(flags,ctx+768);
      const left=f(1n);
      const pc=mem.readBigUInt64LE(ctx+776);
      outcomes.push(pc);
      assert.ok(traceReturn(path,good.words,1n,left,pc));
      assert.equal(checkedTraceReturn(path,good.words,1n,left,mem,base,base+4),image===good);
    }
    assert.notEqual(...outcomes);
  };
  for (let cond=0;cond<14;cond++) for (let flags=0;flags<16;flags++)
    check(0x54000000+cond,0x54000000+(cond^1),0n,flags);
  for (const op of [0x34,0x35,0xb4,0xb5]) for (const reg of [0,31])
    for (const x of [0n,1n,1n<<32n,(1n<<64n)-1n])
      check(op*2**24+reg,(op^1)*2**24+reg,x,0);
});

test('a retry must be explained by the uncommitted base or branch register',()=>{
  for (const [word,x,retry] of [
    [0xd61f0000,base+4,false], [0xd61f0000,base+8,true],
    [0xd63f0000,base+4,false], [0xd65f0000,base+2**32+4,true],
    [0xf9000001,base-8,false], [0xf9000001,base-7,true],
    [0xf9000001,base+7,true], [0xf9000001,base+8,false],
    [0xf9400001,base,false], [0xf9400001,mem.length-7,true],
    [0xf8408401,mem.length-8,false], // post-index +8
    [0xf8408c01,mem.length-8,true], // pre-index +8
    [0xf85f8001,0x400000,true], [0xf9400401,0xfffffffffffffff8n,true],
  ]) {
    const words=[word,0x17ffffff], path=put(words);
    assert.ok(emitLoop(memory,path));
    mem.writeBigUInt64LE(BigInt(x),ctx);
    mem.writeBigUInt64LE(BigInt(base),ctx+776);
    assert.ok(traceReturn(path,words,2n,2n,BigInt(base)));
    assert.equal(checkedTraceReturn(path,words,2n,2n,mem,base,base+8),retry,word.toString(16));
  }
});

test('scheduler declines two concatenated laps reported as one recording',()=>{
  // Both branches are executable and the full PC matches. The recorder
  // would have returned on the first backedge before writing slot one.
  put([0x14000000]);
  let calls=0;
  const stop=Error('back in interpreter');
  const run=(head,_sp,fuel,_hash,mode)=>{
    if(++calls===3) throw stop;
    assert.equal(mode,calls===1?4:5);
    mem.writeBigUInt64LE(fuel-BigInt(calls),ctx+784);
    if(calls===1) return 3;
    assert.equal(head,base);
    mem.writeUInt32LE(head,0x240000);
    mem.writeUInt32LE(head,0x240004);
    return 5;
  };
  const stats={compiled:0,entries:0,instructions:0};
  assert.throws(()=>schedule({memory,context_size:()=>792,run},base,base+128,20n,true,stats),
    error=>error===stop);
  assert.equal(stats.compiled,0);
  assert.equal(stats.entries,0);
});
