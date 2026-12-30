// SPDX-License-Identifier: Apache-2.0
// Tiny programs with no compiler or library dependencies. Use the virtual
// X4 stack as input, and return X7 via the normal X28 call gate.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';

const vm = new WebAssembly.Module(readFileSync(new URL('./.build/vm.wasm',import.meta.url)));
const pc = 0x400000;
const sp = 0x800000;
const callGate = 0xd63f0380;
const halt = Object.freeze({});
function machine(words, values, limit=100n) {
  const calls = [];
  const {run,memory} = new WebAssembly.Instance(vm,{env:{
    syscall: (n,a,b,c) => {
      calls.push([n,BigInt.asUintN(64,a),b,c]);
      if (n === 1n) return c;
      throw halt;
    },
    fault: (at,i,info) => { throw Error('fault '+(at>>>0)+' '+(i>>>0)+' '+info); },
  }}).exports;
  const data = new DataView(memory.buffer);
  words.forEach((word,i)=>data.setUint32(pc+i*4,word,true));
  values.forEach((bits,i)=>data.setBigUint64(sp+i*8,bits,true));
  try { run(pc,sp,limit,0,0); }
  catch (e) { if (e !== halt) throw e; }
  return calls;
}

function fp(op,values,wide=true,flags=false) {
  const view = new DataView(new ArrayBuffer(8));
  const bits = values.map(x=>{
    if (wide) view.setFloat64(0,x,true);
    else view.setFloat32(0,x,true);
    return view.getBigUint64(0,true);
  });
  const words = [];
  for (let i=0;i<bits.length;i++) {
    words.push(0xf9400081+(i<<10),0x9e670020+i); // LDR X1,[X4,#8*i], FMOV Di,X1
  }
  words.push(op+(wide ? 0x400000 : 0),
    flags ? 0xd53b4207 : 0x9e660007,callGate); // MRS X7,NZCV or FMOV X7,D0
  const result = machine(words,bits)[0][1];
  if (flags) return Number(result>>28n);
  view.setBigUint64(0,result,true);
  return wide ? view.getFloat64(0,true) : view.getFloat32(0,true);
}

test('scalar rounding, flags, signed zero, subnormals and fused cancellation',()=>{
  for (const wide of [true,false]) {
    for (const [a,b,f] of [[1,2,8],[2,1,2],[0,-0,6],[NaN,1,3],[Infinity,Infinity,6]]) {
      assert.equal(fp(0x1e212000,[a,b],wide,true),f);
    }
    const small = wide ? Number.MIN_VALUE : 2**-149;
    assert.equal(fp(0x1e212800,[small,small],wide),small*2);
    assert.equal(fp(0x1e211800,[-0,2],wide),-0);
    assert.equal(fp(0x1e21c000,[9],wide),3);
    assert.equal(fp(0x1e244000,[-2.5],wide),-2);
    assert.equal(fp(0x1e254000,[-2.5],wide),-3);
    assert.equal(fp(0x1e24c000,[-2.5],wide),-2);
    assert.equal(fp(0x1e25c000,[-2.5],wide),-2);
    const fraction = wide ? 2**-27 : 2**-13;
    assert.equal(fp(0x1f020020,[-1,1+fraction,1-fraction],wide),-fraction*fraction);
  }
});

test('stack reporter, unsupported instruction and finite budget',()=>{
  // MOV X0,2; MOV X8,64; MOV X1,12; MOV X2,4; SVC 0; BRK 1
  const calls = machine([0xd2800040,0xd2800808,0xd2800181,0xd2800082,0xd4000001,0xd4200020],[]);
  assert.deepEqual(calls,[[1n,2n,12n,4n],[231n,133n,0n,0n]]);
  assert.throws(()=>machine([0],[]),/fault 4194304 0/);
  assert.throws(()=>machine([0x14000000],[],7n),/fault 4194304 4294967295 7/);
});
