// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {checkSegment,packageProgram} from '../host.mjs';

const runtime = readFileSync(new URL('../.build/vm.wasm', import.meta.url));
const base = 0x400000;
const imports = {env:{syscall:assert.fail,fault:assert.fail}};

// Minimal layout fixture for the packager. Never jump into the test data.
for (const size of [16373,16374,16383,16384,2097151,2097152]) {
  const elf = Buffer.alloc(size+8,0x5a);
  elf.fill(0,0,256);
  elf.writeUInt32LE(0x464c457f);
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
