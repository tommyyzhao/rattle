// SPDX-License-Identifier: Apache-2.0
// Capture the startup frame from inside a guest, before it writes its stack.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {execute,packageProgram,programModule} from '../host.mjs';

const runtime=readFileSync(new URL('../.build/vm.wasm',import.meta.url));
const capacity=1<<20;
const {runProgram}=await import(pathToFileURL(resolve(process.env.RATTLE_DIST??'.','rattle.mjs')));
function guest(extent) {
  const elf=Buffer.alloc(512);
  for(const [offset,value] of [[0,0x464c457f],[4,0x010102],[16,0xb70003],[20,1],[24,256],
    [32,64],[52,64+56*65536],[56,1],[64,1],[68,5],[96,512],[104,extent],
    [328,0x1000005c],[332,0x17ffffcd]]) elf.writeUInt32LE(value,offset);
  // write(1, X4, 1 MiB), exit(0)
  const code=[0xd2800020,0xd2800027,0x91000086,0xd2a00202,0xd63f0380,
    0xd2800007,0xd2801ce0,0xd63f0380];
  code.forEach((w,i)=>elf.writeUInt32LE(w,128+4*i));
  const wasm=packageProgram(runtime,elf);
  const packed=programModule(runtime,wasm);
  assert.throws(()=>runProgram(wasm,{args:['a\0b']}),/invalid argument/);
  assert.throws(()=>runProgram(wasm,{name:'a\0b'}),/invalid argument/);
  const raw=new WebAssembly.Module(runtime);
  return (argv,mode)=>{
    if(mode==='api') {
      const [name,...args]=argv;
      const result=runProgram(wasm,{name,args,instructions:32n});
      assert.equal(result.code,0);
      assert.equal(result.stdout.length,capacity);
      return result.stdout;
    }
    const output=[];
    const code=execute(mode==='raw'?raw:packed,mode==='raw'?elf:null,argv,
      new Map(),Buffer.alloc(0),{fast:mode==='fast',instructions:32n,
        writeOutput:(fd,b)=>{assert.equal(fd,1);output.push(Buffer.from(b));}});
    assert.equal(code,0);
    const bytes=Buffer.concat(output);
    assert.equal(bytes.length,capacity);
    return bytes;
  };
}

function inspect(frame,argv,sp) {
  const slot=i=>Number(frame.readBigUInt64LE(8*i));
  const count=slot(0);
  assert.equal(count,argv.length);
  let cursor=8*(count+7);
  for(let i=0;i<count;i++) {
    assert.equal(slot(i+1),sp+cursor);
    const end=frame.indexOf(0,cursor);
    assert.ok(end>=cursor);
    assert.deepEqual(frame.subarray(cursor,end),Buffer.from(argv[i]));
    cursor=end+1;
  }
  assert.deepEqual([1,2,3,4,5,6].map(i=>slot(count+i)),[0,0,6,4096,0,0]);
  assert.ok(frame.subarray(cursor).every(x=>x===0));
  return frame.subarray(0,cursor);
}

for(const extent of [512,0x4000001]) {
  const run=guest(extent);
  const sp=0x400000+Math.ceil(extent/65536)*65536+0x4000000;
  for(const argv of [['main'],['tool','','abc',''],['λ','猫','a b','🦀']]) {
    const frame=inspect(run(argv,'raw'),argv,sp);
    for(const mode of ['slow','fast','api']) assert.deepEqual(inspect(run(argv,mode),argv,sp),frame);
    console.log(extent,frame.toString('hex'));
  }
  for(const mode of ['raw','fast','api']) {
    const last='x'.repeat(capacity-66);
    assert.equal(inspect(run([last],mode),[last],sp).length,capacity-1);
    assert.throws(()=>run([last+'x'],mode),/arguments too large/);
  }
}
