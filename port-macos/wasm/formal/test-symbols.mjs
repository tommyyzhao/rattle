// SPDX-License-Identifier: Apache-2.0
// Inspect the staged ELF with the independent native reader. Invoke actual
// baseline symbols through the guest ABI, without the command-line parser.
import assert from 'node:assert/strict';
import {checkObjects} from './objects.mjs';
import {compileLoop,emitLoop} from '../loops.mjs';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';

const {buildStages,runProgram}=await import(pathToFileURL(resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs')));
const local=new URL('../linux-arm64/',import.meta.url);
const native=fileURLToPath(existsSync(local)?local:new URL('../../linux-arm64/',import.meta.url));
const source=readFileSync(resolve(native,'wordmath.rt'));
assert.equal(createHash('sha256').update(source).digest('hex'),
  '455c07608e99029e65702e8ff3065b74f1822c3d1684add725305a9a64034291');
const {elf,wasm,object,bodies}=buildStages('wordmath.rt',{'wordmath.rt':source});
console.log('wordmath-elf',createHash('sha256').update(elf).digest('hex'));
const symbols=JSON.parse(execFileSync('python3',['-c',`
from native_elf import symbols
import json,sys
wanted={b'wordmath::'+x:x.decode() for x in (b'difference',b'product',b'larger')}
wanted[b'core::num::unsigned::arithmetic::impl-u64::wrapping_mul']='helper'
wanted[b'core::num::unsigned::arithmetic::impl-u64::wrapping_sub']='subtract'
result=symbols(sys.stdin.buffer.read(),wanted,max_bytes=8192)
print(json.dumps({wanted[k]:v for k,v in result.items()}))
`],{input:elf,cwd:native,encoding:'utf8'}));

checkObjects(process.env.RATTLE_DIST??'.build/dist',object,symbols,bodies);
const base=0x400000, ctx=0x200000, stack=0x4000000, stop=0x5000000;
const {memory,run}=new WebAssembly.Instance(new WebAssembly.Module(wasm),{
  env:{fault:assert.fail,syscall:assert.fail}
}).exports;
// The final BSS can extend beyond the initial 128 MiB. Match the cold
// host growth before checking zero-fill, then take a fresh buffer view.
let high=0;
for(let i=0;i<elf.readUInt16LE(56);i++) {
  const p=Number(elf.readBigUInt64LE(32))+56*i;
  if(elf.readUInt32LE(p)===1)
    high=Math.max(high,Number(elf.readBigUInt64LE(p+16)+elf.readBigUInt64LE(p+40)));
}
const initial=memory.buffer.byteLength;
const required=Math.ceil((base+high)/65536)*65536+(65<<20);
assert.ok(required<=1024**3);
if(required>initial) memory.grow((required-initial)/65536);
const mem=Buffer.from(memory.buffer);
assert.equal(mem.length,Math.max(initial,required));
console.log('memory',initial,base+high,mem.length);
const zero=Buffer.alloc(65536);
function checkZero(lo,hi) {
  for(let p=lo;p<hi;p+=zero.length) {
    const n=Math.min(zero.length,hi-p);
    assert.ok(mem.subarray(base+p,base+p+n).equals(zero.subarray(0,n)));
  }
}
// Record the complete program-header table and the startup pair. Check
// actual initialized bytes before the first guest call changes memory.
const tableEnd=Number(elf.readBigUInt64LE(32))+56*elf.readUInt16LE(56);
const stub=Number(elf.readBigUInt64LE(24))+72;
const limit=elfOffset();
const header=elf.subarray(0,tableEnd), pair=elf.subarray(stub,stub+8);
assert.deepEqual(mem.subarray(base,base+limit),elf.subarray(0,limit));
assert.deepEqual(mem.subarray(base+stub,base+stub+8),pair);
let prev=0;
for(let i=0;i<elf.readUInt16LE(56);i++) {
  const p=Number(elf.readBigUInt64LE(32))+56*i;
  if(elf.readUInt32LE(p)!==1) continue;
  const addr=Number(elf.readBigUInt64LE(p+16));
  const end=addr+Number(elf.readBigUInt64LE(p+32));
  const top=addr+Number(elf.readBigUInt64LE(p+40));
  assert.ok(prev<=addr && end<=top && base+top<=mem.length);
  checkZero(prev,addr);
  checkZero(end,top);
  prev=end;
}
assert.equal(prev,limit);
console.log('elf64',header.toString('hex'),pair.toString('hex'),limit);
const set=(i,x)=>mem.writeBigUInt64LE(BigInt(x),ctx+i*8);
const get=i=>mem.readBigUInt64LE(ctx+i*8);
function call(pc,a,b) {
  mem.fill(0,ctx,ctx+792);
  set(4,stack); set(6,b); set(7,a); set(97,base+pc);
  mem.writeBigUInt64LE(BigInt(stop),stack);
  // Mode 5 suspends at the designated address before fetching a word.
  const event=run(stop,0,513n,0,5);
  assert.ok(event>=4 && event<=515);
  assert.equal(get(97),BigInt(stop));
  assert.equal(get(98),513n-BigInt(event-3));
  assert.equal(get(4),BigInt(stack+8));
  return get(0);
}

const wrap=n=>BigInt.asUintN(64,n);
const reference={difference:(a,b)=>wrap(a-b),product:(a,b)=>wrap(a*b),larger:(a,b)=>a>b?a:b};
const edges=[0n,1n,2n,1n<<32n,(1n<<63n)-1n,1n<<63n,wrap(-2n),wrap(-1n)];
const pairs=edges.flatMap(a=>edges.map(b=>[a,b]));
let seed=0x2834fen;
const next=()=>seed=wrap(seed*6364136223846793005n+1n);
for(let i=0;i<256;i++) pairs.push([next(),next()]);
for(const [name,expected] of Object.entries(reference)) {
  const [pc,words]=symbols[name];
  for(const [i,word] of words.entries()) assert.equal(mem.readUInt32LE(base+pc+4*i),word);
  for(const [a,b] of pairs) assert.equal(call(pc,a,b),expected(a,b),name+' '+a+' '+b);
  console.log(name,pc,words.length,pairs.length);
}
for(const [a,b] of [pairs[7],pairs.at(-1)]) {
  const result=runProgram(wasm,{args:[String(a),String(b)]});
  assert.equal(result.code,0);
  assert.equal(result.stdout.toString(),Object.values(reference).map(f=>f(a,b)).join(' ')+'\n');
}

// Bind the formal instruction list to the linked symbol and the loaded
// memory checked above. Inverting CSINC changes unsigned max into min.
const model=readFileSync(new URL('Selection.lean',import.meta.url),'utf8');
const text=model.match(/def code : List Nat := \[([^\]]+)\]/)[1];
const expected=text.split(',').map(s=>Number(s.trim()));
const [pc,words]=symbols.larger;
assert.equal(expected.length,30);
assert.deepEqual(words.slice(14,44),expected);
const inverted=Buffer.from(wasm);
const offset=wasm.length-elfOffset()+pc+21*4;
function elfOffset() {
  let end=0;
  for(let i=0;i<elf.readUInt16LE(56);i++) {
    const p=Number(elf.readBigUInt64LE(32))+i*elf.readUInt16LE(54);
    if(elf.readUInt32LE(p)===1)
      end=Math.max(end,Number(elf.readBigUInt64LE(p+8)+elf.readBigUInt64LE(p+32)));
  }
  return end;
}
assert.equal(inverted.readUInt32LE(offset),0x9a9f27f1);
inverted.writeUInt32LE(0x9a9f37f1,offset);
assert.ok(WebAssembly.validate(inverted));
const wrong=runProgram(inverted,{args:['3','2']});
assert.equal(wrong.code,0);
assert.equal(wrong.stdout.toString(),'1 6 2\n');
assert.notEqual(wrong.stdout.toString(),runProgram(wasm,{args:['3','2']}).stdout.toString());
console.log('matched 30 selection words and distinguished an inverted conditional select');

// Close an observed function call with one branch in unused guest memory.
// Keep the stack outside the code interval so writes exercise the JIT.
const calls=readFileSync(new URL('Calls.lean',import.meta.url),'utf8');
function certificate(name) {
  const raw=calls.split('def '+name+' : Path := [')[1].split(']')[0];
  return [...raw.matchAll(/\((\d+),(0x[0-9a-f]+)\)/g)].map(([,p,w])=>[Number(p),Number(w)]);
}
const callerSlots=new Set(JSON.parse(calls.match(/def scratch : List W := (\[[0-9,]+\])/)[1]));
const elfEnd=elfOffset();
const landing=0x1000000, fp=0x12345678n;
const helpers={subtract:'difference',helper:'product'};
for(const [name,expected] of Object.entries({...reference,subtract:reference.difference,helper:reference.product})) {
  const [offset]=symbols[name], entry=base+offset;
  const parent=helpers[name];
  const permitted=parent?new Set([8,32,40,48]):callerSlots;
  let stack=0x4000000;
  assert.ok(landing>=base+elfEnd && landing<stack-512);
  mem.writeUInt32LE(0x14000000+(((entry-landing)/4)&0x3ffffff),landing);
  const traces=new Map();
  function start(a,b,target=landing) {
    mem.fill(0,ctx,ctx+792);
    mem.fill(0xa5,stack-512,stack+32);
    if(parent) {
      for(let r=1;r<31;r++) set(r,wrap(a+BigInt(r)*b));
      // Include equality at the signed stack guard.
      set(15,(a&1n)?stack-104:0);
    }
    set(4,stack); set(5,fp); set(6,b); set(7,a); set(97,entry);
    mem.writeBigUInt64LE(BigInt(target),stack);
  }
  function checkProduct(path) {
    const model=readFileSync(new URL('Segments.lean',import.meta.url),'utf8');
    const body=Buffer.from(JSON.parse(model.match(/def productBytes : Bytes := (\[[0-9, ]+\])/)[1]));
    const at=base+192752;
    assert.equal(path.filter(pc=>pc===at).length,1);
    assert.equal(mem.readUInt32LE(at),0x9b117c00);
    const full=Buffer.from(emitLoop(memory,path).bytes);
    const pos=full.indexOf(body);
    assert.ok(pos>0 && pos===full.lastIndexOf(body));
    // Repeat translation after removing just the guest multiplication.
    // The two code-section lengths can differ. Everything from the
    // locals declaration onwards must match after deleting the fragment.
    const without=Buffer.alloc(Math.max(...path)+4);
    mem.copy(without,0,0,without.length);
    without.writeUInt32LE(0xd503201f,at);
    const nop=Buffer.from(emitLoop(without,path).bytes);
    assert.ok(WebAssembly.validate(nop));
    const locals=Buffer.from([1,37,126]);
    const startFull=full.indexOf(locals), startNop=nop.indexOf(locals);
    assert.ok(startFull>0 && startNop>0 && pos>startFull);
    assert.deepEqual(Buffer.concat([full.subarray(startFull,pos),full.subarray(pos+body.length)]),
      nop.subarray(startNop));
    assert.equal(full[pos+6],126);
    full[pos+6]=124;
    assert.ok(WebAssembly.validate(full));
    start(3n,2n);
    const changed=new WebAssembly.Instance(new WebAssembly.Module(full),{e:{m:memory}}).exports.f;
    assert.equal(changed(BigInt(path.length)),0n);
    assert.equal(get(0),5n);
    console.log('matched linked product bytes and distinguished i64.add');
  }
  for(const [a,b] of pairs) {
    if(parent) stack=0x4000000+Number(b&255n)*16;
    start(a,b);
    const live=parent?Array.from({length:31},(_,r)=>get(r)):[];
    const count=run(landing,0,513n,0,5)-3;
    assert.ok(count>0 && count<=512);
    if(parent) {
      assert.equal(count,23);
      for(let r=0;r<31;r++) if(![0,4,16,17].includes(r)) assert.equal(get(r),live[r]);
    }
    const path=Array.from({length:count},(_,i)=>mem.readUInt32LE(0x240000+4*i));
    assert.ok(path.every(p=>p>=base && p+4<=base+elfEnd && !(p&3)));
    assert.equal(get(98),513n-BigInt(count));
    assert.equal(get(97),BigInt(landing));
    assert.equal(get(0),expected(a,b));
    assert.equal(get(4),BigInt(stack+8));
    assert.equal(get(5),fp);
    assert.equal(mem.readBigUInt64LE(stack),BigInt(landing));
    for(let off=8;off<=512;off+=8) if(!permitted.has(off))
      assert.equal(mem.readBigUInt64LE(stack-off),0xa5a5a5a5a5a5a5a5n,'unexpected store at -'+off);
    assert.ok(mem.subarray(stack+8,stack+32).every(x=>x===0xa5));
    const frame=Buffer.from(mem.subarray(stack-512,stack+32));
    const state=Buffer.from(mem.subarray(ctx,ctx+772));
    const key=path.join(',');
    if(!traces.has(key)) {
      const label=name==='larger'?(a<b?'right':'left'):name;
      const recorded=path.map(p=>[p-base,mem.readUInt32LE(p)]);
      assert.deepEqual(recorded,parent?certificate(parent).slice(18,41):certificate(label));
      for(const [pos,w] of recorded) assert.equal(elf.readUInt32LE(pos),w);
      if(name==='product') checkProduct([...path,landing]);
      const loop=compileLoop(memory,[...path,landing]);
      assert.ok(loop,name+' path '+key);
      traces.set(key,loop);
    }
    start(a,b);
    const loop=traces.get(key), fuel=BigInt(count+1);
    assert.equal(loop(fuel),0n);
    assert.equal(get(97),BigInt(entry));
    assert.deepEqual(mem.subarray(ctx,ctx+772),state);
    assert.deepEqual(mem.subarray(stack-512,stack+32),frame);
    // A different caller target must retry the indirect branch, without
    // charging either the branch or the synthetic landing instruction.
    start(a,b,stop);
    assert.equal(loop(fuel),2n);
    assert.equal(get(97),BigInt(path.at(-1)));
    assert.equal(run(0,0,1n,0,3),1);
    assert.equal(get(97),BigInt(stop));
    assert.equal(get(0),expected(a,b));
    assert.equal(get(5),fp);
    assert.equal(get(4),BigInt(stack+8));
  }
  if(parent) {
    // One byte past the guard threshold leaves the observed path before
    // the first post-guard instruction. Stop before running the probe.
    start(3n,5n);
    set(15,stack-103);
    assert.equal(run(entry+32,0,9n,0,5)-3,8);
    assert.equal(get(97),BigInt(entry+32));
    const guardState=Buffer.from(mem.subarray(ctx,ctx+772));
    const guardFrame=Buffer.from(mem.subarray(stack-512,stack+32));
    start(3n,5n);
    set(15,stack-103);
    const left=traces.values().next().value(24n);
    assert.equal(get(97),BigInt(entry+32));
    assert.equal(left,16n);
    assert.deepEqual(mem.subarray(ctx,ctx+772),guardState);
    assert.deepEqual(mem.subarray(stack-512,stack+32),guardFrame);
  }
  assert.equal(traces.size,name==='larger'?2:1);
  console.log('linked JIT',name,traces.size,pairs.length);
}
if(process.argv.length>2) {
  assert.ok(process.argv.length===4 || process.argv.length===6);
  assert.equal(process.argv[2],'--elf-out');
  if(process.argv.length===6) {
    assert.equal(process.argv[4],'--object-out');
    writeFileSync(process.argv[5],object,{flag:'wx'});
    console.log('wordmath-object',createHash('sha256').update(object).digest('hex'));
  }
  writeFileSync(process.argv[3],elf,{flag:'wx'});
}
