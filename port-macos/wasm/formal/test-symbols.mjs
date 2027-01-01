// SPDX-License-Identifier: Apache-2.0
// Inspect the staged ELF with the independent native reader. Invoke actual
// baseline symbols through the guest ABI, without the command-line parser.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {existsSync,readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';

const {buildStages,runProgram}=await import(pathToFileURL(resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs')));
const local=new URL('../linux-arm64/',import.meta.url);
const native=fileURLToPath(existsSync(local)?local:new URL('../../linux-arm64/',import.meta.url));
const source=readFileSync(resolve(native,'wordmath.rt'));
assert.equal(createHash('sha256').update(source).digest('hex'),
  '455c07608e99029e65702e8ff3065b74f1822c3d1684add725305a9a64034291');
const {elf,wasm}=buildStages('wordmath.rt',{'wordmath.rt':source});
const symbols=JSON.parse(execFileSync('python3',['-c',`
from native_elf import symbols
import json,sys
wanted={b'wordmath::'+x:x.decode() for x in (b'difference',b'product',b'larger')}
result=symbols(sys.stdin.buffer.read(),wanted,max_bytes=8192)
print(json.dumps({wanted[k]:v for k,v in result.items()}))
`],{input:elf,cwd:native,encoding:'utf8'}));

const base=0x400000, ctx=0x200000, stack=0x4000000, stop=0x5000000;
const {memory,run}=new WebAssembly.Instance(new WebAssembly.Module(wasm),{
  env:{fault:assert.fail,syscall:assert.fail}
}).exports;
const mem=Buffer.from(memory.buffer);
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
