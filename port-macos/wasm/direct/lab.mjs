// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {corpus,driver} from './corpus.mjs';
import {compileDirect,parse,evaluate} from './direct.mjs';

const hash=x=>createHash('sha256').update(x).digest('hex');
const json=x=>JSON.stringify(x,(_,v)=>typeof v==='bigint'?String(v):v);
const word=x=>BigInt.asUintN(64,x);

function repeat(fn,[x,b,n]) {
  for(let i=0;i<n;i++) x=word(fn(x,b));
  return x;
}

// Only retain reductions that reproduce the observed disagreement.
export function reduce(input,fails) {
  assert.ok(fails(input),'mismatch did not replay');
  let best=input.slice();
  for(const i of [2,0,1]) {
    for(let bit=i===2?30:63;bit>=0;bit--) {
      const trial=best.slice();
      trial[i]=i===2 ? best[i]&~(1<<bit) : best[i]&~(1n<<BigInt(bit));
      if(trial[i]!==best[i] && fails(trial)) best=trial;
    }
  }
  assert.ok(fails(best));
  return best;
}

export function compare(source,wasm,cases) {
  return compareExports(source,new WebAssembly.Instance(new WebAssembly.Module(wasm)).exports,cases);
}

function compareExports(source,exports,cases) {
  const leaves=parse(source);
  assert.deepEqual(Object.keys(exports),[...leaves.keys()]);
  const results=[];
  for(const input of cases) for(const [name,node] of leaves) {
    const reference=args=>repeat((a,b)=>evaluate(node,a,b),args);
    const actual=args=>repeat(exports[name],args);
    const expected=reference(input);
    if(actual(input)!==expected) {
      const small=reduce(input,args=>reference(args)!==actual(args));
      throw Error(json({name,input,small,expected:reference(small),actual:actual(small)}));
    }
    results.push(String(expected));
  }
  return results.join('\n')+'\n';
}

async function lab({seed,kit,out,model}) {
  if(model && !kit) throw Error('--model requires --kit');
  const {source,cases,names}=corpus(Number(seed));
  const {wasm,sourceSha256,wasmSha256,terms}=compileDirect(source);
  let expected,proof;
  if(model) {
    process.env.RATTLE_ANTT_PROFILE='compact';
    const {checked}=await import('./checked.mjs');
    const verified=await checked(await import(pathToFileURL(resolve(kit))),readFileSync(model,'utf8'),source);
    proof=verified.receipt;
    assert.equal(proof.sourceSha256,sourceSha256);
    assert.equal(proof.wasmSha256,wasmSha256);
    expected=compareExports(source,verified.exports,cases);
  } else expected=compare(source,wasm,cases);
  const report={seed:Number(seed),node:process.version,v8:process.versions.v8,arch:process.arch,
    sourceSha256,wasmSha256,bytes:wasm.length,functions:names.length,inputs:cases.length,
    results:cases.length*names.length,outputSha256:hash(expected),proof};
  if(out) {
    mkdirSync(out);
    for(const [file,data] of Object.entries({'library.rt':source,'library.wasm':wasm,
      'terms.json':json(terms),'cases.json':json(cases),'expected.txt':expected,
      'check.rt':source+driver(names)})) writeFileSync(resolve(out,file),data,{flag:'wx'});
  }
  if(kit) {
    const {createCompiler,runProgram,doctor}=await import(pathToFileURL(resolve(kit)));
    const build=createCompiler();
    const files={'check.rt':source+driver(names)};
    const built=build('check.rt',files);
    const hit=build('check.rt',files);
    assert.equal(hit.timings.cached,true);
    assert.deepEqual(hit.wasm,built.wasm);
    report.compiler={kit:doctor().kit,vm:doctor().vm,source:hash(files['check.rt']),
      artifact:hash(built.wasm),timings:built.timings,cached:true};
    for(const fast of [false,true]) {
      const start=performance.now();
      const {code,stdout,stderr,stats}=runProgram(built.wasm,{
        args:[String(cases.length),...cases.flat().map(String)],fast,profile:true});
      const mode=fast?'jit':'interpreter';
      report[mode]={ms:performance.now()-start,...stats,outputSha256:hash(stdout)};
      assert.equal(code,0,stderr.toString().slice(-500));
      assert.equal(stderr.length,0);
      for(const k of ['compiled','entries','instructions'])
        assert.ok(fast?stats[k]>0:stats[k]===0,'unexpected '+mode+' '+k);
      if(!stdout.equals(Buffer.from(expected))) {
        const actual=stdout.toString().split('\n'),want=expected.split('\n');
        const i=want.findIndex((x,i)=>actual[i]!==x);
        throw Error(json({mode,seed,i,name:names[i%names.length],input:cases[Math.floor(i/names.length)],
          actual:actual[i],expected:want[i],bytes:stdout.length,expectedBytes:expected.length}));
      }
    }
  }
  console.log(json(report));
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  await lab(parseArgs({options:{seed:{type:'string',default:'3911'},kit:{type:'string'},model:{type:'string'},out:{type:'string'}}}).values);
