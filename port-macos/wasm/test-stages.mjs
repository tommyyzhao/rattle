// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';
import {checkVersions,compareStages} from './compiler.mjs';

import {stageHeader,objectChecksum} from './object.mjs';

const cli=resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs');
const {buildStages,replayStages,runProgram,createCompiler}=await import(pathToFileURL(cli));
const runtime=readFileSync(new URL('.build/vm.wasm',import.meta.url));
const root='main.rt';
const sources={
  [root]:'mod math; fn main() { println!("{}",math::sum(10000)); }',
  'math.rt':`#[inline(never)]
pub fn sum(n:u64)->u64 {
    let mut acc=0u64;
    let mut i=0u64;
    while i<n { acc += i; i += 1; }
    acc
}
`,
};
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
test('rebuild two modules through bodies, object, ELF and the loaded Wasm image',t=>{
  const record=buildStages(root,sources);
  const {bodies,object,elf,wasm}=record;
  for(const key of ['bodies','object','elf','wasm'])
    t.diagnostic(key+' '+record[key].length+' '+hash(record[key]));
  assert.throws(()=>checkVersions(bodies,object,[]),/missing library version/);
  assert.throws(()=>checkVersions(object,bodies,[]),/wrong compiler stage/);
  const limits=Buffer.from(object), {offset}=stageHeader(limits,'object');
  limits[offset]^=1;
  limits.writeBigUInt64LE(objectChecksum(limits.subarray(offset,offset+4)),offset+4);
  assert.throws(()=>checkVersions(bodies,limits,[]),/stage limits differ/);
  assert.throws(()=>checkVersions(bodies,object,[limits]),/library limits differ/);
  assert.throws(()=>checkVersions(bodies,Buffer.concat([object,Buffer.of(0)]),[]),/invalid object/);
  const changed=Buffer.from(bodies);
  changed[changed.indexOf(10)+10]^=1;
  assert.throws(()=>checkVersions(changed,object,[]),/versions checksum/);
  assert.throws(()=>compareStages(record,{...record,root:'other.rt'}),/root differs/);
  assert.throws(()=>compareStages(record,{...record,sources:{...record.sources,
    [root]:Buffer.from(sources[root]+' ')}}),/sources differ/);
  for(const stage of ['bodies','object','elf','wasm']) {
    const bytes=Buffer.from(record[stage]);
    bytes[bytes.length-1]^=1;
    if(stage==='wasm') assert.ok(WebAssembly.validate(bytes));
    assert.throws(()=>compareStages(record,{...record,[stage]:bytes}),new RegExp(stage+' differs'));
  }
  // Independent ELF64 program header traversal and actual V8 initialization.
  const {memory}=new WebAssembly.Instance(new WebAssembly.Module(wasm),
    {env:{fault:assert.fail,syscall:assert.fail}}).exports;
  assert.ok(wasm.subarray(0,runtime.length).equals(runtime));
  const mem=Buffer.from(memory.buffer,0x400000);
  let end=0;
  const loads=[];
  const u64=at=>Number(elf.readBigUInt64LE(at));
  for(let i=0;i<elf.readUInt16LE(56);i++) {
    const p=u64(32)+i*elf.readUInt16LE(54);
    if(elf.readUInt32LE(p)!==1) continue;
    const start=u64(p+8), length=u64(p+32), extent=u64(p+40);
    assert.equal(start,u64(p+16));
    assert.ok(start>=end && extent>=length);
    assert.ok(mem.subarray(start,start+length).equals(elf.subarray(start,start+length)));
    assert.ok(mem.subarray(start+length,start+extent).every(b=>b===0));
    end=start+length;
    loads.push(elf.readUInt32LE(p+4));
  }
  assert.deepEqual(loads,[4,5,6]);
  assert.ok(wasm.subarray(-end).equals(elf.subarray(0,end)));
  assert.ok(end<elf.length);
  const replayed=replayStages(root,{'math.rt':Buffer.from(sources['math.rt']),[root]:sources[root]},record);
  assert.ok(wasm.equals(replayed));
  assert.ok(createCompiler()(root,sources).wasm.equals(replayed));
  for(const fast of [false,true]) {
    const result=runProgram(replayed,{fast,profile:true});
    assert.equal(result.code,0);
    assert.equal(result.stderr.length,0);
    assert.equal(result.stdout.toString(),'49995000\n');
    if(fast) assert.ok(result.stats.instructions>0);
  }
});
