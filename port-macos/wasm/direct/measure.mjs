// SPDX-License-Identifier: Apache-2.0
// Independent workload. Compute the operation sequence before printing
// Rattle source, with no dependency on the direct compiler's expression tree.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {compileDirect} from './direct.mjs';

const mask=(1n<<64n)-1n;
let state=0x123456789abcdefn;
const next=()=>state=(6364136223846793005n*state+1442695040888963407n)&mask;
const jobs=[];
for(let i=0;i<128;i++) {
  const initial=Number(next()>>63n);
  const steps=[];
  for(let j=0;j<1+(i%16);j++)
    steps.push({op:Number(next()%3n),index:Number(next()%3n),constant:next()});
  jobs.push({initial,steps});
}
function reference(job,a,b) {
  let x=job.initial===0?a:b;
  for(const {op,index,constant} of job.steps) {
    const y=index===0?a:index===1?b:constant;
    if(op===0) x+=y;
    if(op===1) x-=y;
    if(op===2) x*=y;
    x&=mask;
  }
  return x;
}

const source=jobs.map(({initial,steps},i)=>{
  const expression=steps.reduce((s,{op,index,constant})=>
    s+'.wrapping_'+['add','sub','mul'][op]+'('+['a','b',String(constant)][index]+')',['a','b'][initial]);
  return '#[inline(never)]\npub fn mix_'+i+'(a: u64, b: u64) -> u64 { '+expression+' }\n';
}).join('\n');

const edges=[0n,1n,63n,64n,mask>>1n,1n<<63n,mask-1n,mask];
const inputs=edges.flatMap(a=>edges.map(b=>[a,b]));
for(let i=0;i<256;i++) inputs.push([next(),next()]);
const expected=inputs.flatMap(([a,b])=>jobs.map(job=>reference(job,a,b)));
const {wasm,module,wasmSha256}=compileDirect(source);
const functions=Object.values(new WebAssembly.Instance(module).exports);
const outputs=new BigUint64Array(expected.length);
function execute() {
  let offset=0;
  for(const [a,b] of inputs) for(const f of functions) outputs[offset++]=f(a,b);
  assert.equal(offset,expected.length);
}
function measure(fn,verify) {
  const times=[];
  for(let i=0;i<26;i++) {
    const start=performance.now();
    const result=fn();
    const elapsed=performance.now()-start;
    verify(result);
    if(i>=5) times.push(elapsed);
  }
  times.sort((a,b)=>a-b);
  return {samples:times.length,medianMs:times[10],p95Ms:times[19]};
}
const build=measure(()=>compileDirect(source),x=>assert.deepEqual(x.wasm,wasm));
const run=measure(execute,()=>assert.deepEqual(Array.from(outputs),expected));
console.log(JSON.stringify({node:process.version,v8:process.versions.v8,arch:process.arch,
  wasmSha256,outputSha256:createHash('sha256').update(expected.join('\n')).digest('hex'),
  functions:jobs.length,inputs:inputs.length,results:expected.length,build,run}));
