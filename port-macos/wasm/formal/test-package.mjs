// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {checkSegment,packageProgram,checkedRuntime} from '../host.mjs';

const runtime = readFileSync(new URL('../.build/vm.wasm', import.meta.url));
const base = 0x400000;
const imports = {env:{syscall:assert.fail,fault:assert.fail}};

// Minimal layout fixture for the packager. Never jump into the test data.
for (const size of [16373,16374,16383,16384,2097151,2097152]) {
  const elf = Buffer.alloc(size+8,0x5a);
  elf.fill(0,0,256);
  elf.writeUInt32LE(0x464c457f);
  elf.writeUInt32LE(0x010102,4);
  elf.writeUInt32LE(1,20);
  elf.writeUInt32LE(64+56*65536,52);
  elf.writeUInt32LE(5,68);
  elf.writeUInt32LE(0xb70003,16);
  elf.writeBigUInt64LE(128n,24);
  elf.writeBigUInt64LE(64n,32);
  elf.writeUInt16LE(1,56);
  elf.writeUInt32LE(1,64);
  elf.writeBigUInt64LE(BigInt(size),96);
  elf.writeBigUInt64LE(BigInt(size),104);
  elf.writeUInt32LE(0x1000005c,200);
  elf.writeUInt32LE(0x14000000,204);
  const file = elf.subarray(0,size);
  const wasm = packageProgram(runtime,elf);
  const {memory} = new WebAssembly.Instance(new WebAssembly.Module(wasm),imports).exports;
  assert(Buffer.from(memory.buffer,base,size).equals(file));
  assert.equal(new Uint8Array(memory.buffer)[base+size],0);
  for (const offset of [0,runtime.length,runtime.length+1,runtime.length+7,
                         wasm.length-size-1,wasm.length-1]) {
    const wrong = Buffer.from(wasm);
    wrong[offset] ^= 1;
    assert.throws(()=>checkSegment(runtime,file,wrong));
    if (offset === wasm.length-1) assert(WebAssembly.validate(wrong));
  }
  assert.throws(()=>checkSegment(runtime,file,wasm.subarray(0,-1)));
  assert.throws(()=>checkSegment(runtime,file,Buffer.concat([wasm,Buffer.from([0,1,0])])));
}
console.log('six segment sizes, V8 memory and 48 negative controls passed');

// Tiny valid runtimes. Each rejected variant violates one host assumption.
const part = (id, body) => [id,body.length,...body];
const name = s => [s.length,...Buffer.from(s)];
function fixture({pages=2048, start=false, data=false, count=false,
                  memory='memory', imports='fault', swap=false, extra=[]}={}) {
  return Buffer.from([
    0,97,115,109,1,0,0,0,
    ...part(1,[3,96,3,127,127,126,0,96,7,...Array(7).fill(126),1,126,96,0,0]),
    ...part(2,[2,...name('env'),...name(imports),0,+swap,...name('env'),...name('syscall'),0,+!swap]),
    ...(start ? part(3,[1,2]) : []),
    ...part(5,[1,0,128|(pages&127),pages>>7]),
    ...part(7,[1,...name(memory),2,0]),
    ...extra,
    ...(start ? part(8,[2]) : []),
    ...(count ? part(12,[0]) : []),
    ...(start ? part(10,[1,2,0,11]) : []),
    ...(data ? part(11,[0]) : []),
  ]);
}
checkedRuntime(fixture({extra:part(0,[0,8,11,12])}));
for (const options of [{pages:2047},{start:true},{data:true},{count:true},
                       {memory:'ram'},{imports:'other'},{swap:true}]) {
  const bytes = fixture(options);
  assert(WebAssembly.validate(bytes));
  assert.throws(()=>checkedRuntime(bytes),/runtime/);
  assert.throws(()=>packageProgram(bytes,Buffer.alloc(0)),/runtime/);
}
console.log('seven valid incompatible runtimes rejected');
