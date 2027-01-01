// SPDX-License-Identifier: Apache-2.0
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {execute,packageProgram,programModule} from './host.mjs';

const runtime=readFileSync(new URL('.build/vm.wasm',import.meta.url));
const base=0x400000;
function image() {
  const elf=Buffer.alloc(544);
  for(const [pos,value] of [[0,0x464c457f],[4,0x010102],[16,0xb70003],[20,1],[24,256],
    [32,64],[52,64+56*65536],[56,2],[64,1],[68,4],[96,192],[104,224],[120,1],[124,5],
    [128,256],[136,256],[152,256],[160,288],[328,0x1000005c],[332,0x14000001]])
    elf.writeUInt32LE(value,pos);
  elf.fill(0xab,176,192);
  elf.fill(0xcd,336,512);
  elf.fill(0xef,512);
  return elf;
}

test('the prefix loader preserves both load regions and clears every zero-fill tail',()=>{
  const elf=image();
  const app=packageProgram(runtime,elf);
  const mod=programModule(runtime,app);
  const {memory}=new WebAssembly.Instance(mod,{env:{syscall:assert.fail,fault:assert.fail}}).exports;
  const expected=Buffer.alloc(544);
  elf.copy(expected,0,0,192);
  elf.copy(expected,256,256,512);
  assert.deepEqual(Buffer.from(memory.buffer,base,544),expected);
});

test('both production paths reject incompatible ELF layouts even in valid Wasm',()=>{
  const app=packageProgram(runtime,image());
  for(const [at,value] of [[4,0x010101],[4,0x010202],[52,64+48*65536],[104,257],
    [192,1],[223,1],[255,1],[124,4],[332,0x17ffffd5],[32,512]]) {
    const elf=image();
    if(at===255) elf.writeUInt8(value,at);
    else elf.writeUInt32LE(value,at);
    const changed=Buffer.from(app);
    elf.copy(changed,app.length-512,0,512);
    assert.ok(WebAssembly.validate(changed));
    const reject=/layout|outside loaded image|expected a Rattle/;
    assert.throws(()=>packageProgram(runtime,elf),reject,String(at));
    assert.throws(()=>programModule(runtime,changed),reject,String(at));
  }
});

test('argument text leaves one mapped byte below the heap',()=>{
  // Guest startup reads the byte after the last terminator.
  assert.throws(()=>execute(new WebAssembly.Module(runtime),image(),['x'.repeat((1<<20)-65)]),
    /arguments too large/);
});
