// SPDX-License-Identifier: Apache-2.0
// Compare fresh instantiations of the same compiled computation. The
// reference composes affine transformations by squaring in O(log n).
import {strict as assert} from 'node:assert';
import {readFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const dist = resolve(process.env.RATTLE_DIST ?? '.');
const {runProgram,createCompiler} = await import(pathToFileURL(join(dist,'rattle.mjs')));
const bytes = process.argv[2] ? readFileSync(process.argv[2]) :
  createCompiler()('main.rt',{'main.rt':readFileSync(new URL('bench.rt',import.meta.url))}).wasm;
const old = process.argv[3] ? readFileSync(process.argv[3]) : bytes;
const word = x=>BigInt.asUintN(64,x);
function reference(n,a) {
  let b=7n, m=6364136223846793005n, k=1n, c=0n, delta=13n;
  while (n) {
    if (n%2) {
      a=word(m*a+k*b+c);
      b=word(b+delta);
    }
    [m,k,c,delta]=[word(m*m),word(m*k+k),word(m*c+k*delta+c),word(2n*delta)];
    n=Math.floor(n/2);
  }
  return a;
}
function measure(fast,n,seed) {
  const expected = reference(n,seed);
  const start = performance.now();
  const result = runProgram(fast ? bytes : old,{fast,args:[String(n),String(seed)]});
  const elapsed = performance.now()-start;
  assert.equal(result.code,0,result.stderr.toString());
  assert.equal(result.stdout.toString(),expected+'\n');
  return Math.round(elapsed);
}
const n = Number(process.env.ROUNDS ?? 3000000);
const samples = Number(process.env.SAMPLES ?? 3);
const timings = {slow:[],fast:[]};
for (let i=0; i<samples; i++) {
  const seed=word(-1n-BigInt(i)*1000000007n);
  for (const fast of i%2 ? [false,true] : [true,false]) {
    const ms=measure(fast,n,seed);
    console.log({fast,n,seed,ms});
    timings[fast?'fast':'slow'].push(ms);
  }
}
const median = times=>[...times].sort((a,b)=>a-b)[Math.floor(times.length/2)];
console.log(JSON.stringify({node:process.version,arch:process.arch,n,...timings,
  baseline:old===bytes?'fast:false':'previous runtime',speedup:median(timings.slow)/median(timings.fast)}));
