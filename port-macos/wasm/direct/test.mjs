// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {compileDirect,parse,u64} from './direct.mjs';
import {compare} from './lab.mjs';
import {corpus} from './corpus.mjs';

const leaf=(body,name='f')=>'#[inline(never)]\npub fn '+name+'(a: u64, b: u64) -> u64 { '+body+' }\n';
const word=x=>BigInt.asUintN(64,x);

test('signed LEB boundaries on both sides of every sign transition',()=>{
  const literals=new Set([0n,1n,2n**64n-1n]);
  for(let bit=6n;bit<=63n;bit+=7n)
    for(const sign of [-1n,1n]) for(const d of [-1n,0n,1n]) literals.add(word(sign*(1n<<bit)+d));
  literals.add(1n<<63n);
  for(const n of literals) {
    const {module}=compileDirect(leaf('a.wrapping_add('+n+')'));
    assert.equal(word(new WebAssembly.Instance(module).exports.f(0n,0n)),n);
  }
});

test('multibyte lengths, indices, section sizes and deterministic rebuilds',()=>{
  const body='a'+'.wrapping_add(9223372036854775808)'.repeat(16);
  for(const count of [1,127,128,129,256]) {
    const source=Array.from({length:count},(_,i)=>leaf(body,'x'+i)).join('\n');
    const {wasm,module}=compileDirect(source);
    assert.deepEqual(wasm,compileDirect(source).wasm);
    const exports=new WebAssembly.Instance(module).exports;
    assert.equal(Object.keys(exports).length,count);
    assert.equal(exports['x'+(count-1)](13n,-1n),13n);
    if(count===256) assert.throws(()=>parse(source+leaf('a')));
  }
});

test('reject unsupported syntax, aliases, overflows, duplicate exports, suffixes',()=>{
  for(const s of ['',leaf('a')+leaf('b'),leaf('a')+'#[unconfined]\nfn main() {}',
    leaf('a')+'\0',leaf('a')+'// hidden',leaf('a','fn'),leaf('a','main'),leaf('a','a'.repeat(64)),
    leaf('a').replace('u64','i64'),leaf('a').replace('{','ensures x { true } {'),
    ...['b | a','a | a','a + b','a.wrapping_div(b)','a.wrapping_mul(01)','a.wrapping_add(-1)',
      'if a <= b { a } else { b }','a.wrapping_mul(18446744073709551616)',
      'a'+'.wrapping_sub(a)'.repeat(17)].map(x=>leaf(x))]) assert.throws(()=>parse(s));
  for(const s of ['','-1','00','1e3','18446744073709551616',null]) assert.throws(()=>u64(s));
});

test('valid add to sub mutation yields a replayable one-bit counterexample',()=>{
  const src=leaf('a.wrapping_add(b)');
  const {wasm}=compileDirect(src);
  assert.equal(wasm.at(-2),124);
  wasm[wasm.length-2]=125;
  assert.ok(WebAssembly.validate(wasm));
  const fail=cases=>assert.throws(()=>compare(src,wasm,cases),e=>{
    const {small,expected,actual}=JSON.parse(e.message);
    assert.deepEqual(small,['0','1',1]);
    assert.equal(expected,'1');
    assert.equal(actual,'18446744073709551615');
    return true;
  });
  fail([[123n,63n,17]]);
  fail([[0n,1n,1]]);
});

test('seeded library comparison',()=>{
  for(let i=1;i<=16;i++) {
    const {source,cases}=corpus(i*7919);
    compare(source,compileDirect(source).wasm,cases);
  }
});
