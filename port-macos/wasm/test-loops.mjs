// SPDX-License-Identifier: Apache-2.0
import {readFileSync} from 'node:fs';
import {strict as assert} from 'node:assert';
import test from 'node:test';
import {compileLoop,conditionCode,compareBranch} from './loops.mjs';
import {schedule} from './scheduler.mjs';

const ctx=0x200000, base=0x400000, data=0x500000;
const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
function machine() {
  return new WebAssembly.Instance(vm,{env:{
    syscall:()=>{ throw Error('unexpected syscall'); },
    fault:(pc,i)=>{ throw Error('fault '+pc+' '+i); },
  }}).exports;
}
function install(memory,words) {
  const code=new Uint32Array(memory.buffer,base,words.length);
  code.set(words);
  return words.map((_,i)=>base+4*i);
}
function context(memory,values) {
  const mem=Buffer.from(memory.buffer);
  mem.fill(0,ctx,ctx+792);
  values.forEach((v,i)=>mem.writeBigUInt64LE(BigInt.asUintN(64,BigInt(v)),ctx+i*8));
  mem.writeBigUInt64LE(BigInt(base),ctx+776);
  return mem;
}
test('trace agrees with the ARM64 decoder on registers, NZCV, memory and exact fuel',()=>{
  const {run,memory}=machine();
  let seed=0x1234567890abcdefn;
  const next=()=>seed=BigInt.asUintN(64,seed*6364136223846793005n+1n);
  const cases=[
    [0xab010002,0xd53b4203,0xeb010004,0xd53b4205,0x9b017c06],
    [0xd2801232,0xf2a42352,0xf2c24692,0xf2e23472,0x928000f0,0x100000d4],
    [0xf80000e0,0xf84000e2,0xb80080e1,0x384080e3,0x784080e4,0xb84080e5],
    [0xf81f8ce0,0xf84084e6,0x8a010002,0xaa010003,0xca010004,0xea010005],
    [0xab010002,0xd53b4210,0xd2630210,0xd51b4210,0x9a9f07f1,0xb3401e20,0xd3401c00],
    [0x9ac12002,0x9ac12403,0x9ac12804,0x9ac12c05,0x9b019806],
    [0xeb01001f,...Array.from({length:16},(_,i)=>0x9a810002+(i<<12)+i)],
  ];
  const edge=[0n,1n,-1n,1n<<63n,(1n<<63n)-1n];
  for (const ops of cases) {
    const path=install(memory,[...ops,0x14000000|(-ops.length&0x3ffffff)]);
    const loop=compileLoop(memory,path);
    assert(loop);
    for (let j=0;j<64;j++) {
      const a=j<25 ? edge[j%5] : next();
      const b=j<25 ? edge[Math.floor(j/5)] : next();
      const initial=[a,b,next(),next(),next(),next(),next(),data+16];
      const mem=context(memory,initial);
      mem.fill(0,data,data+64);
      const count=BigInt(path.length*(j+1));
      assert.equal(run(0,0,count,0,3),1);
      const expected=Buffer.from(mem.subarray(ctx,ctx+784));
      const bytes=Buffer.from(mem.subarray(data,data+64));
      context(memory,initial);
      mem.fill(0,data,data+64);
      assert.equal(loop(count+1n),1n);
      assert.deepEqual(mem.subarray(ctx,ctx+784),expected);
      assert.deepEqual(mem.subarray(data,data+64),bytes);
    }
  }
});

test('side exit charges the executed prefix, invalidation and unsupported instructions fall back',()=>{
  const {memory}=machine();
  const mem=context(memory,[3]);
  const path=install(memory,[0xf1000400,0x54ffffe1]); // SUBS X0,X0,1; B.NE -4
  const loop=compileLoop(memory,path);
  assert.equal(loop(10000n),9994n);
  assert.equal(mem.readBigUInt64LE(ctx),0n);
  assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(base+8));
  mem.writeUInt32LE(0,base);
  assert.equal(loop(10n),10n);
  assert.equal(compileLoop(memory,path),undefined);
  const bad=compileLoop(memory,install(memory,[0xf80000e0,0x17ffffff]));
  for (const ptr of [0,ctx,base,0x100500000n,memory.buffer.byteLength-1]) {
    context(memory,[5,0,0,0,0,0,0,ptr]);
    assert.equal(bad(10n),10n);
  }
});

test('preemption, deadlock and a shared instruction limit',()=>{
  const cpu=machine();
  install(cpu.memory,[0x14000000]);
  assert.throws(()=>schedule(cpu,base,data,100000n,true),/budget/);
  // MOV X0,202; MOV X7,X4; MOV X6,128; (X2, X10 start at 0); BLR X28.
  install(cpu.memory,[0xd2801940,0xaa0403e7,0xd2801006,0xd63f0380]);
  assert.throws(()=>schedule(cpu,base,data,100n,false),/deadlock/);
});

test('trace side exits conserve fuel across chunks, including a zero-cost retry',()=>{
  const {memory,run}=machine();
  const nop=0xd503201f;
  // BR X0 retries itself on an unexpected target. CBNZ X0 exits after
  // executing the branch. The observed path falls through to B head.
  for (const j of [0,1,7]) {
    for (const indirect of [true,false]) {
      const path=install(memory,[...Array(j).fill(nop),indirect ? 0xd61f0000 : 0xb5000040,
        0x14000000|(-(j+1)&0x3ffffff)]);
      const loop=compileLoop(memory,path);
      const n=BigInt(path.length);
      for (const fuel of [0n,n-1n,n,n+1n,1024n*n-1n,1024n*n,1024n*n+1n,2048n*n]) {
        const spent=fuel<n ? 0n : BigInt(j+Number(!indirect));
        const initial=[base+4*(j+2)];
        const mem=context(memory,initial);
        if (spent) assert.equal(run(0,0,spent,0,3),1);
        const expected=Buffer.from(mem.subarray(ctx,ctx+784));
        context(memory,initial);
        assert.equal(loop(fuel),fuel-spent);
        assert.deepEqual(mem.subarray(ctx,ctx+784),expected);
      }
    }
  }
  const loop=compileLoop(memory,install(memory,[0xf1000400,0x54ffffe1]));
  for (const turns of [1023n,1024n,1025n,2048n]) {
    for (const fuel of [2047n,2048n,2049n,4096n,4097n]) {
      const done=turns<fuel/2n ? turns : fuel/2n;
      const mem=context(memory,[turns]);
      assert.equal(loop(fuel),fuel-2n*done);
      assert.equal(mem.readBigUInt64LE(ctx),turns-done);
      assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(done===turns ? base+8 : base));
    }
  }
});

test('ADDS and SUBS match unbounded integer results and signed overflow',()=>{
  const {memory,run}=machine();
  const sign=1n<<63n, modulus=2n*sign;
  const edges=[0n,1n,5n,sign-1n,sign,sign+1n,modulus-1n];
  for (const sub of [false,true]) {
    // ADDS/SUBS X2,X0,X1; MRS X3,NZCV; B head
    const path=install(memory,[sub ? 0xeb010002 : 0xab010002,0xd53b4203,0x17fffffe]);
    const loop=compileLoop(memory,path);
    for (const a of edges) for (const b of edges) {
      const wide=sub ? a-b : a+b;
      const signed=BigInt.asIntN(64,a)+(sub ? -1n : 1n)*BigInt.asIntN(64,b);
      const result=BigInt.asUintN(64,wide);
      const carry=sub ? wide>=0n : wide>=modulus;
      const flags=(result>=sign ? 8 : 0)|(result===0n ? 4 : 0)|
        (carry ? 2 : 0)|(signed < -sign || signed>=sign ? 1 : 0);
      for (const fast of [true,false]) {
        const mem=context(memory,[a,b]);
        if (fast) assert.equal(loop(3n),0n);
        else assert.equal(run(0,0,3n,0,3),1);
        assert.equal(mem.readBigUInt64LE(ctx+16),result);
        assert.equal(mem.readBigUInt64LE(ctx+24),BigInt(flags)<<28n);
        assert.equal(mem.readUInt32LE(ctx+768),flags);
      }
    }
  }
});

test('all B.cond and CSEL predicates agree with the checked fragments',()=>{
  const model=readFileSync(new URL('formal/Conditions.lean',import.meta.url),'utf8');
  const rows=JSON.parse(model.match(/^def code : List \(List Nat\) := (.*)$/m)[1]);
  assert.equal(rows.length,16);
  // Bit f of each independent truth mask is the answer for NZCV=f.
  const masks=[0xf0f0,0x0f0f,0xcccc,0x3333,0xff00,0x00ff,0xaaaa,0x5555,
    0x0c0c,0xf3f3,0xaa55,0x55aa,0x0a05,0xf5fa,0xffff,0xffff];
  const {memory,run}=machine();
  for (let c=0;c<16;c++) {
    const branch=0x54000040+c; // B.cond +8
    const select=0x9a810002+(c<<12); // CSEL X2,X0,X1
    assert.deepEqual(conditionCode(branch),rows[c]);
    assert.deepEqual(conditionCode(select>>>12),rows[c]);
    for (const backward of [false,true]) {
      // Predict fallthrough for the forward branch, taken for B.cond -8.
      const words=backward ? [select,0xd503201f,0x54ffffc0+c] : [select,branch,0x17fffffe];
      const loop=compileLoop(memory,install(memory,words));
      assert(loop);
      for (let f=0;f<16;f++) {
        const take=!!(masks[c] & (1<<f));
        const remaining=!backward && take ? 1n : 0n;
        for (const fast of [false,true]) {
          const mem=context(memory,[17,29]);
          mem.writeUInt32LE(f,ctx+768);
          if (fast) assert.equal(loop(3n),remaining);
          else assert.equal(run(0,0,3n-remaining,0,3),1);
          assert.equal(mem.readBigUInt64LE(ctx),17n);
          assert.equal(mem.readBigUInt64LE(ctx+8),29n);
          assert.equal(mem.readBigUInt64LE(ctx+16),take ? 17n : 29n);
          assert.equal(mem.readUInt32LE(ctx+768),f);
          assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(take===backward ? base : base+12));
        }
      }
    }
  }
});

test('branch targets, equal successors, and invalid recorded destinations',()=>{
  const {memory,run}=machine();
  const mem=Buffer.from(memory.buffer);
  const end=mem.length;
  for (const path of [[],[base-4],[base+1],[end-2],[end],[NaN],[base+0.5],
                      [base,2**32+base],Array(513).fill(base)])
    assert.equal(compileLoop(memory,path),undefined);

  // Both outcomes land at PC+4. There must be no early exit on either.
  for (const first of [0x54000020,0xb4000020,0x35000020]) {
    const loop=compileLoop(memory,install(memory,[first,0x17ffffff]));
    for (const bit of [0,1]) {
      context(memory,[bit]);
      mem.writeUInt32LE(bit*4,ctx+768);
      assert.equal(loop(6n),0n);
      assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(base));
    }
  }

  // Force a side exit at the first word; fallthrough is the observed path.
  // The expected destination uses signed offsets specified before encoding.
  for (const [pc,delta] of [[base,-1048576],[base,1048572],[base,0],
                            [end-1048572,1048568],[end-1048572,1048572]]) {
    for (const [op,x] of [[0x54000000,0n],[0x34000000,1n<<32n],
                          [0xb4000000,0n],[0x35000000,1n],[0xb5000000,1n<<32n]]) {
      mem.writeUInt32LE(op+((delta/4 & 0x7ffff)<<5),pc);
      mem.writeUInt32LE(0x17ffffff,pc+4);
      const loop=compileLoop(memory,[pc,pc+4]);
      for (const fast of [false,true]) {
        context(memory,[x]);
        mem.writeUInt32LE(4,ctx+768);
        mem.writeBigUInt64LE(BigInt(pc),ctx+776);
        if (fast) assert.equal(loop(2n),1n);
        else assert.equal(run(0,0,1n,0,3),1);
        assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(pc+delta));
        if (pc+delta===end) assert.throws(()=>run(0,0,1n,0,3),/fault/);
      }
    }
  }
});

test('B and BL sign boundaries, return address and wrap before fetch',()=>{
  const {memory,run}=machine();
  for (const link of [false,true]) {
    for (const delta of [-134217728,-4,0,4,134217724]) {
      const word=(link ? 0x94000000 : 0x14000000)+(delta/4 & 0x3ffffff);
      const path=install(memory,[word]);
      const mem=context(memory,[]);
      assert.equal(run(0,0,1n,0,3),1);
      assert.equal(mem.readBigUInt64LE(ctx+776),BigInt.asUintN(64,BigInt(base+delta)));
      assert.equal(mem.readBigUInt64LE(ctx+240),link ? BigInt(base+4) : 0n);
      if (base+delta<ctx || base+delta>=mem.length)
        assert.throws(()=>run(0,0,1n,0,3),/fault/);
      if (delta!==0) assert.equal(compileLoop(memory,path),undefined);
    }
    const op=link ? 0x94000002 : 0x14000002;
    install(memory,[op,0xd503201f,0x17fffffe]);
    const loop=compileLoop(memory,[base,base+8]);
    const mem=context(memory,[]);
    assert.equal(loop(2n),0n);
    assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(base));
    assert.equal(mem.readBigUInt64LE(ctx+240),link ? BigInt(base+4) : 0n);
  }
});

test('resume checks the full PC at fetch time and uses the current memory size',()=>{
  const faults=[];
  const {memory,run}=new WebAssembly.Instance(vm,{env:{
    syscall:assert.fail,
    fault:(_lr,_word,pc)=>{ faults.push(BigInt.asUintN(64,pc)); throw Error('fetch fault'); },
  }}).exports;
  function fetch(pc) {
    const mem=context(memory,[0xd503201f]); // NOP at the context floor
    mem.writeBigUInt64LE(pc,ctx+776);
    return run(0,0,1n,0,3);
  }
  const end=BigInt(memory.buffer.byteLength);
  install(memory,[0xd503201f]);
  for (const pc of [0x1ffffcn,(1n<<32n)+BigInt(base),(1n<<64n)-4n,end]) {
    assert.throws(()=>fetch(pc),/fetch fault/);
    assert.equal(faults.pop(),pc);
  }
  assert.equal(fetch(0x200000n),1);
  memory.grow(1);
  Buffer.from(memory.buffer).writeUInt32LE(0xd503201f,Number(end));
  assert.equal(fetch(end),1);
  assert.equal(faults.length,0);
});

test('an untaken invalid target does not fault, impossible successors decline',()=>{
  const {memory,run}=machine();
  const pc=memory.buffer.byteLength-8;
  const mem=context(memory,[]);
  mem.writeUInt32LE(0x54000040,pc); // EQ targets first word past end
  mem.writeUInt32LE(0x17ffffff,pc+4);
  const loop=compileLoop(memory,[pc,pc+4]);
  assert.equal(compileLoop(memory,[pc,base]),undefined);
  mem.writeBigUInt64LE(BigInt(pc),ctx+776);
  assert.equal(loop(2n),0n);
  assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(pc));
  assert.equal(run(0,0,2n,0,3),1);
  assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(pc));
});

test('CBZ and CBNZ raw opcodes and emitted bytes match the Lean predicates',()=>{
  const model=readFileSync(new URL('formal/Branches.lean',import.meta.url),'utf8');
  const rows=JSON.parse(model.match(/^def code : List \(List \(List Nat\)\) := (\[[\s\S]*?\n\])$/m)[1]);
  const opcodes=[0x34,0x35,0xb4,0xb5];
  for (let top=0;top<256;top++) {
    const kind=opcodes.indexOf(top);
    for (const field of [0,1,0x3ffff,0x40000,0x7ffff]) {
      for (let rt=0;rt<32;rt++) {
        const word=top*2**24+field*32+rt;
        assert.deepEqual(compareBranch(word),kind<0 ? undefined : rows[kind][rt]);
      }
    }
  }
});

test('compare branches select the right register and width on either recorded path',()=>{
  const {memory,run}=machine();
  const values=[0n,1n,1n<<31n,1n<<32n,1n<<63n,(1n<<64n)-1n];
  for (const bits of [32,64]) for (const nonzero of [false,true]) {
    for (let rt=0;rt<32;rt++) {
      const op=(bits===32 ? 0x34000000 : 0xb4000000)+(nonzero ? 0x1000000 : 0);
      // Either successor unconditionally jumps back to the head.
      install(memory,[op+64+rt,0x17ffffff,0x17fffffe]);
      for (const predicted of [false,true]) {
        const loop=compileLoop(memory,[base,base+(predicted ? 8 : 4)]);
        assert(loop);
        for (const input of values) {
          const take=(rt!==31 && BigInt.asUintN(bits,input)!==0n)===nonzero;
          const initial=Array(31).fill(input===0n ? 1n : 0n);
          if (rt!==31) initial[rt]=input;
          const mem=context(memory,initial);
          mem.writeUInt32LE(11,ctx+768);
          const start=Buffer.from(mem.subarray(ctx,ctx+784));
          const spent=take===predicted ? 2n : 1n;
          assert.equal(run(0,0,spent,0,3),1);
          const expected=Buffer.from(mem.subarray(ctx,ctx+784));
          assert.equal(expected.readBigUInt64LE(776),BigInt(spent===2n ? base : base+(take ? 8 : 4)));
          assert.deepEqual(expected.subarray(0,776),start.subarray(0,776));
          start.copy(mem,ctx);
          assert.equal(loop(2n),2n-spent);
          assert.deepEqual(mem.subarray(ctx,ctx+784),expected);
        }
      }
    }
  }
});

test('five register patterns distinguish every CBZ and CBNZ source in V8',()=>{
  // Execute the actual fragment as a function of fuel and X0..X30.
  // The i32 result must be exactly zero or one, not merely truthy.
  const section=(id,bytes)=>[id,bytes.length,...bytes];
  function instantiate(fragment) {
    const body=[0,...fragment,11];
    const wasm=Uint8Array.from([
      0,97,115,109,1,0,0,0,
      ...section(1,[1,96,32,...Array(32).fill(126),1,127]),
      ...section(3,[1,0]),...section(7,[1,1,102,0,0]),
      ...section(10,[1,body.length,...body]),
    ]);
    return new WebAssembly.Instance(new WebAssembly.Module(wasm)).exports.f;
  }
  for (const op of [0x34,0x35,0xb4,0xb5]) {
    const signatures=[];
    for (let rt=0;rt<32;rt++) {
      const check=instantiate(compareBranch(op*2**24+rt));
      let pattern=0;
      for (let bit=0;bit<5;bit++) {
        const regs=Array.from({length:31},(_,i)=>(i>>bit)&1 ? 0n : 2n);
        const result=check(0n,...regs);
        assert.equal(result,((rt>>bit)&1)^(op&1));
        pattern|=result<<bit;
      }
      signatures.push(pattern);
    }
    assert.equal(new Set(signatures).size,32);
  }
});
