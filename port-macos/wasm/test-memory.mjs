// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileLoop,emitLoop} from './loops.mjs';

const vm=new WebAssembly.Module(readFileSync(new URL('.build/vm.wasm',import.meta.url)));
const ctx=0x200000, pc=0x480000, cell=0x540003;
const u64=x=>BigInt.asUintN(64,x);
function machine() {
  const {memory,run}=new WebAssembly.Instance(vm,{env:{syscall:assert.fail,
    fault:(at,i,addr)=>{throw Error('fault '+at+' '+(i>>>0)+' '+u64(addr));}}}).exports;
  function reset(words,ptr,value=0x1122334455667788n) {
    const m=Buffer.from(memory.buffer);
    words.forEach((word,i)=>m.writeUInt32LE(word>>>0,pc+4*i));
    m.fill(0,ctx,ctx+792);
    m.writeBigUInt64LE(value,ctx);
    m.writeBigUInt64LE(u64(BigInt(ptr)),ctx+8);
    m.writeUInt32LE(13,ctx+768);
    m.writeUInt32LE(pc,ctx+776);
    return m;
  }
  return {memory,run,reset};
}
const path=[pc,pc+4], back=0x17ffffff;

test('scaled signed adapter loads preserve negative bytes, halves and words',()=>{
  const {reset,run}=machine();
  for(const opcode of [0x39800000,0x79800000,0xb9800000]) {
    const mem=reset([opcode+32,back],cell);
    mem.fill(255,cell,cell+8);
    assert.equal(run(0,0,2n,0,3),1);
    assert.equal(mem.readBigUInt64LE(ctx),u64(-1n));
  }
});

test('signed memory operations compile without admitting reserved sizes',()=>{
  const {reset,memory}=machine();
  for(const op of [0x3980,0x7980,0xb980,0x39c0,0x79c0,0x3880,0x7880,0xb880,0x38c0,0x78c0]) {
    reset([op*65536+32,back],cell);
    assert.ok(compileLoop(memory,path),op.toString(16));
  }
  for(const op of [0xf980,0xf9c0,0xb9c0,0xf880,0xf8c0,0xb8c0,0x38a0]) {
    reset([op*65536+32,back],cell);
    assert.equal(emitLoop(memory,path),undefined);
  }
});

// Mode 4 denotes scaled imm12. All other modes carry a signed imm9.
function word(size,opc,mode,imm,d=0) {
  const fields=mode===4 ? 0x39000000+imm*1024 :
    0x38000000+(imm&511)*4096+mode*1024;
  return size*2**30+opc*2**22+fields+32+d;
}

test('immediate memory forms agree with byte and register semantics',()=>{
  const {reset,run,memory}=machine();
  let seed=83405n;
  const random=()=>seed=u64(seed*6364136223846793005n+1442695040888963407n);
  let cases=0;
  for(let size=0;size<=3;size++) for(let opc=0;opc<=3;opc++) {
    if(opc>=2 && size+opc>4) continue;
    const width=1<<size, bits=width*8, sign=1n<<BigInt(bits-1);
    for(let mode=0;mode<=4;mode++) for(const imm of mode===4?[0,1,2048,4095]:[-256,-1,0,1,255]) {
      const delta=mode===4 ? imm*width : imm;
      const ptr=cell-(mode===1 ? 0 : delta);
      const words=[word(size,opc,mode,imm),back];
      reset(words,ptr);
      const loop=compileLoop(memory,path);
      assert.ok(loop,words[0].toString(16));
      for(const value of [0n,1n,sign-1n,sign,2n*sign-1n,random(),random(),random()]) {
        const low=BigInt.asUintN(bits,value);
        const expected=opc===0 ? value : opc===1 ? low :
          BigInt.asUintN(opc===3?32:64,BigInt.asIntN(bits,low));
        const bytes=Buffer.alloc(10,0xa5);
        for(let i=0;i<(opc ? 8 : width);i++) bytes[i+1]=Number(value>>BigInt(i*8)&255n);
        for(const jit of [false,true]) {
          const m=reset(words,ptr,opc ? ~value&u64(-1n) : value);
          m.fill(0xa5,cell-1,cell+9);
          if(opc) m.writeBigUInt64LE(value,cell);
          if(jit) assert.equal(loop(2n),0n);
          else assert.equal(run(0,0,2n,0,3),1);
          assert.equal(m.readBigUInt64LE(ctx),expected);
          assert.equal(m.readBigUInt64LE(ctx+8),BigInt(ptr+(mode&1 ? delta : 0)));
          assert.equal(m.readUInt32LE(ctx+768),13);
          assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc));
          assert.deepEqual(m.subarray(cell-1,cell+9),bytes);
          cases++;
        }
      }
    }
  }
  assert.equal(cases,13*24*8*2);
});

test('invalid accesses retry at the faulting instruction before writeback',()=>{
  const {reset,run,memory}=machine();
  for(let size=0;size<=3;size++) for(const opc of size===3?[0,1]:[0,1,2]) {
    const op=word(size,opc,1,8), words=[0x91000442,op,0x17fffffe];
    reset(words,cell);
    const loop=compileLoop(memory,[pc,pc+4,pc+8]);
    const end=memory.buffer.byteLength, width=1<<size;
    for(const addr of [0x1fffffn,BigInt(end-width+1),0x100000000n+BigInt(cell),u64(-1n)]) {
      const m=reset(words,addr);
      m.fill(0x55,cell,cell+8);
      assert.equal(loop(3n),2n);
      assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc+4));
      assert.equal(m.readBigUInt64LE(ctx+16),1n);
      assert.equal(m.readBigUInt64LE(ctx+8),addr);
      assert.throws(()=>run(0,0,2n,0,3),{message:'fault '+(pc+4)+' '+op+' '+addr});
      assert.equal(m.readBigUInt64LE(ctx+8),addr);
      assert.equal(m.readBigUInt64LE(cell),0x5555555555555555n);
    }
    reset(words,end-width);
    assert.equal(loop(3n),0n);
    if(!opc) for(const addr of [pc-width,pc-width+1,pc+11,pc+12]) {
      const m=reset(words,addr);
      const retry=addr<pc+12 && addr+width>pc;
      assert.equal(loop(3n),retry?2n:0n);
      assert.equal(m.readBigUInt64LE(ctx+8),BigInt(retry?addr:addr+8));
      assert.deepEqual(words.map((_,j)=>m.readUInt32LE(pc+4*j)),words);
    }
  }
  const words=[word(3,1,0,0),back], end=memory.buffer.byteLength;
  reset(words,end);
  const loop=compileLoop(memory,path);
  assert.equal(loop(2n),2n);
  memory.grow(1);
  const m=reset(words,end);
  m.writeBigUInt64LE(42n,end);
  assert.equal(loop(2n),0n);
  assert.equal(m.readBigUInt64LE(ctx),42n);
});

test('valid unsigned replacement fails the signed byte oracle',()=>{
  const {reset,memory}=machine();
  const m=reset([word(0,2,4,0),back],cell);
  m[cell]=128;
  const bytes=Buffer.from(emitLoop(memory,path).bytes);
  const offset=bytes.indexOf(Buffer.from([0xa7,0x30,0,0,0x21,1]));
  assert.ok(offset>=0);
  const check=()=>{
    assert.ok(WebAssembly.validate(bytes));
    const f=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
    assert.equal(f(2n),0n);
    assert.equal(m.readBigUInt64LE(ctx),u64(-128n),'signed byte');
  };
  check();
  bytes[offset+1]=0x31;
  assert.throws(check,/signed byte/);
  assert.equal(m.readBigUInt64LE(ctx),128n);
});

test('all signed load suffixes match the checked Lean table',()=>{
  const model=readFileSync(new URL('formal/Memory.lean',import.meta.url),'utf8');
  const table=model.split('def emit ')[1].split('| _, _ => []')[0];
  const rows=[...table.matchAll(/^  \| (\d), (\d) => \[([\da-fx,]+)\]$/gm)];
  assert.deepEqual(rows.map(([,s,o])=>s+o).sort(),['02','03','12','13','22']);
  const {reset,memory}=machine();
  for(const [,s,o,list] of rows) for(const mode of [0,1,2,3,4]) for(const d of [0,30,31]) {
    const words=[word(+s,+o,mode,1,d),back];
    reset(words,cell);
    const bytes=Buffer.from(emitLoop(memory,path).bytes);
    assert.ok(WebAssembly.validate(bytes));
    const suffix=Buffer.from([0xa7,...list.split(',').map(Number),...(d===31?[0x1a]:[0x21,d+1])]);
    assert.ok(bytes.includes(suffix),words[0].toString(16));
    assert.equal(bytes.indexOf(suffix),bytes.lastIndexOf(suffix));
  }
});

test('UMULH handles both carries and destination aliasing on actual Wasm',()=>{
  const {reset,run,memory}=machine();
  const values=[0n,1n,2n,0x7fffffffn,0xffffffffn,0x100000000n,0x100000001n,
    0xffffffff00000000n,0x8000000000000000n,u64(-2n),u64(-1n)];
  let seed=83407n;
  const next=()=>seed=u64(seed*6364136223846793005n+1442695040888963407n);
  const pairs=values.flatMap(x=>values.map(y=>[x,y]));
  for(let i=0;i<512;i++) pairs.push([next(),next()]);
  for(const [n,m,d] of [[0,1,17],[0,1,0],[0,1,1],[1,1,1],[31,0,2],[1,31,30],[1,0,31]]) {
    const words=[0x9bc07c00+m*65536+n*32+d,back];
    reset(words,0);
    const loop=compileLoop(memory,path);
    assert.ok(loop);
    for(const [a,b] of pairs) {
      const registers=[a,b,...Array(30).fill(0n)];
      const product=registers[n]*registers[m];
      if(d!==31) registers[d]=product>>64n;
      for(const jit of [false,true]) {
        const mem=reset(words,b,a);
        if(jit) assert.equal(loop(2n),0n);
        else assert.equal(run(0,0,2n,0,3),1);
        for(const k of [0,1,d,17,30,31]) assert.equal(mem.readBigUInt64LE(ctx+8*k),registers[k]);
        assert.equal(mem.readUInt32LE(ctx+768),13);
        assert.equal(mem.readBigUInt64LE(ctx+776),BigInt(pc));
      }
    }
  }
});

test('invoice UMULH emits the proved bytes and rejects a missing carry',()=>{
  const model=readFileSync(new URL('formal/Multiply.lean',import.meta.url),'utf8');
  const list=model.match(/def fragment : List Nat := (\[[\d,\s]+\])/);
  assert.ok(list);
  const fragment=Buffer.from(JSON.parse(list[1]));
  const {reset,memory}=machine();
  const m=reset([0x9bc17c11,back],-1n,u64(-1n));
  const bytes=Buffer.from(emitLoop(memory,path).bytes);
  const offset=bytes.indexOf(fragment);
  assert.ok(offset>=0);
  assert.equal(offset,bytes.lastIndexOf(fragment));
  const check=()=>{
    assert.ok(WebAssembly.validate(bytes));
    const f=new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
    assert.equal(f(2n),0n);
    assert.equal(m.readBigUInt64LE(ctx+17*8),u64(-2n),'carry mismatch');
  };
  check();
  const add=offset+fragment.length-3;
  assert.equal(bytes[add],0x7c);
  bytes[add]=0x7d;
  assert.throws(check,/carry mismatch/);
});

test('low guest addresses retry once and resume with the interpreter state',()=>{
  const {reset,run,memory}=machine();
  for(let size=0;size<4;size++) for(let kind=0;kind<4;kind++) {
    if(kind>=2 && size+kind>4) continue;
    for(const mode of [1,3]) {
      const words=[0x91000442,word(size,kind,mode,8),0x17fffffe];
      const address=0x3fffff, initial=mode===1?address:address-8;
      function prepare() {
        const m=reset(words,initial);
        m.fill(0x95,address-1,address+9);
        return m;
      }
      const m=prepare(), loop=compileLoop(memory,[pc,pc+4,pc+8]);
      assert.equal(run(0,0,2n,0,3),1);
      const state=Buffer.from(m.subarray(ctx,ctx+772));
      const data=Buffer.from(m.subarray(address-1,address+9));
      prepare();
      assert.equal(loop(3n),2n);
      assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc+4));
      assert.equal(m.readBigUInt64LE(ctx+8),BigInt(initial));
      assert.equal(m.readBigUInt64LE(ctx+16),1n);
      assert.equal(m.readBigUInt64LE(address),0x9595959595959595n);
      assert.equal(run(0,0,1n,0,3),1);
      assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc+8));
      assert.deepEqual(m.subarray(ctx,ctx+772),state);
      assert.deepEqual(m.subarray(address-1,address+9),data);
    }
  }
});

test('indexed aliases read updated store data and loads replace writeback',()=>{
  const {reset,run,memory}=machine();
  for(let size=0;size<4;size++) for(let kind=0;kind<4;kind++) {
    if(kind>=2 && kind+size>4) continue;
    for(const mode of [1,3]) for(const imm of [-256,-1,0,255]) {
      const words=[word(size,kind,mode,imm,1),back];
      const ptr=BigInt(cell-(mode===1?0:imm)), bits=8<<size;
      const source=0xfedcba98765432ffn;
      reset(words,ptr);
      const loop=compileLoop(memory,path);
      assert.ok(loop);
      for(const jit of [false,true]) {
        const m=reset(words,ptr);
        m.writeBigUInt64LE(source,cell);
        if(jit) assert.equal(loop(2n),0n);
        else assert.equal(run(0,0,2n,0,3),1);
        const adjusted=ptr+BigInt(imm);
        const target=kind===0?adjusted:kind===1?BigInt.asUintN(bits,source):
          BigInt.asUintN(kind===3?32:64,BigInt.asIntN(bits,source));
        assert.equal(m.readBigUInt64LE(ctx+8),target);
        const mask=(1n<<BigInt(bits))-1n;
        assert.equal(m.readBigUInt64LE(cell),kind?source:(source&~mask)|(adjusted&mask));
      }
    }
  }
});

test('wrapping pre-index retries with the original base and exact fault address',()=>{
  const {reset,run,memory}=machine();
  for(const [ptr,delta] of [[-1n,1],[1n,-256],[-16n,255]]) {
    for(const kind of [0,1]) {
      const op=word(3,kind,3,delta);
      const m=reset([op,back],ptr);
      assert.equal(compileLoop(memory,path)(2n),2n);
      assert.equal(m.readBigUInt64LE(ctx+8),u64(ptr));
      assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc));
      const at=u64(ptr+BigInt(delta));
      assert.throws(()=>run(0,0,1n,0,3),{message:'fault '+pc+' '+op+' '+at});
      assert.equal(m.readBigUInt64LE(ctx+8),u64(ptr));
    }
  }
});

test('repeated stores preserve trace fetches until a crossing store retries',()=>{
  const {reset,run,memory}=machine();
  const words=[word(3,0,1,8),back], count=4097, start=pc-1-8*count;
  const value=0x1122334455667788n;
  const m=reset(words,start,value), loop=compileLoop(memory,path);
  const code=Buffer.from(m.subarray(pc,pc+8));
  m.fill(0,start,pc);
  assert.equal(loop(BigInt(count*2+2)),2n);
  assert.equal(m.readBigUInt64LE(ctx+776),BigInt(pc));
  assert.equal(m.readBigUInt64LE(ctx+8),BigInt(pc-1));
  assert.equal(m[pc-1],0);
  assert.deepEqual(m.subarray(pc,pc+8),code);
  for(let p=start;p<pc-1;p+=8) assert.equal(m.readBigUInt64LE(p),value);
  assert.equal(run(0,0,1n,0,3),1);
  assert.equal(m.readBigUInt64LE(pc-1),value);
  assert.equal(m.readBigUInt64LE(ctx+8),BigInt(pc+7));
  // A cached callback must see changed instructions before reentry.
  m.writeBigUInt64LE(BigInt(pc),ctx+776);
  m.writeBigUInt64LE(BigInt(start),ctx+8);
  const snapshot=Buffer.from(m.subarray(ctx,ctx+784));
  assert.equal(loop(2n),2n);
  assert.deepEqual(m.subarray(ctx,ctx+784),snapshot);
});

test('dependent accesses agree through a complete turn and an early store retry',()=>{
  const {reset,run,memory}=machine();
  const words=[0xf8008420,0x389ff022,0x79000422,0x79400423,0xf90000c3,0xf94000c5,0x17fffffa];
  reset(words,cell);
  const loop=compileLoop(memory,words.map((_,j)=>pc+4*j));
  for(const crossing of [false,true]) for(let high=0;high<256;high++) {
    const value=BigInt(high)<<56n|0x123456789abcdn;
    function start() {
      const m=reset(words,cell,value);
      m.fill(0xa5,cell-1,cell+32);
      m.writeBigUInt64LE(BigInt(crossing?pc-1:cell+16),ctx+48);
      return m;
    }
    const m=start(), count=crossing?4:7;
    assert.equal(run(0,0,BigInt(count),0,3),1);
    const regs=Buffer.from(m.subarray(ctx,ctx+784));
    const data=Buffer.from(m.subarray(cell-1,cell+32));
    start();
    assert.equal(loop(7n),BigInt(7-count));
    assert.deepEqual(m.subarray(ctx,ctx+784),regs);
    assert.deepEqual(m.subarray(cell-1,cell+32),data);
    const signed=BigInt.asIntN(8,BigInt(high));
    assert.equal(m.readBigUInt64LE(ctx+8),BigInt(cell+8));
    assert.equal(m.readBigUInt64LE(ctx+16),u64(signed));
    assert.equal(m.readBigUInt64LE(ctx+24),BigInt.asUintN(16,signed));
    assert.equal(m.readBigUInt64LE(ctx+40),crossing?0n:BigInt.asUintN(16,signed));
    assert.equal(m.readBigUInt64LE(ctx+776),BigInt(crossing?pc+16:pc));
    assert.deepEqual(words.map((_,i)=>m.readUInt32LE(pc+4*i)),words);
  }
});
