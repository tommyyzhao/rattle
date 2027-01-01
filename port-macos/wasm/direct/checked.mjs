// SPDX-License-Identifier: Apache-2.0
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';
import {compileDirect,u64} from './direct.mjs';

const vector=bytes=>'[ '+[...bytes].join(', ')+' ]';
const hash=x=>createHash('sha256').update(x).digest('hex');

// Bound expression depth on the Wasm checker's smaller stack.
function balanced(xs,op) {
  if(xs.length===1) return xs[0];
  const mid=xs.length>>1;
  return '('+balanced(xs.slice(0,mid),op)+op+balanced(xs.slice(mid),op)+')';
}
function chunks(bytes) {
  const xs=[];
  for(let i=0;i<bytes.length;i+=48) xs.push(vector(bytes.slice(i,i+48)));
  return balanced(xs,' ++ ');
}

export function obligations(model,source,{code,terms,wasm}) {
  const names=Object.keys(terms), n=names.length;
  const parts=source.split('\n\n');
  if(parts.length!==n || n!==code.length) throw Error('expected canonical source layout');
  let proof=model;
  const entries=[], bodies=[];
  for(const [i,name] of names.entries()) {
    const term=terms[name], key=vector(Buffer.from(name));
    const raw=vector(Buffer.from(parts[i]+(i+1<n?'\n':'')));
    const bytes=vector(code[i]);
    entries.push('(entry '+key+' '+i+')');
    bodies.push('(body '+bytes+')');
    proof+=`
pub source_${i} : declaration ${key} ${term} ≡ ${raw}
unfolding declaration spelling decimal
source_${i} = refl

pub check_${i} : (a b : ℕ) →
  run a b ${bytes} (stack []) ≡ done (value a b ${term})
unfolding run step finish pick binary value
check_${i} a b = refl
`;
  }
  const total=xs=>balanced(xs.map(x=>'(size '+x+')'),' + ');
  const segments=['header '+n+' '+total(entries),...entries,'code_header '+n+' '+total(bodies),...bodies];
  proof+=`
pub image_bytes : ${balanced(segments,' ++ ')} ≡ ${chunks(wasm)}
unfolding header code_header size zeros body entry sized leb
image_bytes = refl
`;
  return proof;
}

// The kit and model are trusted build inputs. Instantiate only after checking
// the exact bytes in this invocation. Never accept a caller-supplied verdict.
export async function checked(kit,model,source) {
  if(hash(model)!=='9d97a883bfa0a7e9e3a2c2fde1a0649d892999e69853a77113d07a846016e7ed')
    throw Error('unreviewed AnTT model');
  if(process.env.RATTLE_ANTT_PROFILE!=='compact') throw Error('compact AnTT profile required');
  const build=compileDirect(source);
  const proof=obligations(model,source,build);
  const count=28+2*build.code.length;
  const {code,messages}=await kit.checkProof(proof);
  const expected='try/src/Try.antt: '+count+' declaration(s) admitted, 0 rejected, 0 with holes';
  const last=messages.trimEnd().split('\n').at(-1);
  if(code!==0 || !(last===expected || last.startsWith(expected+';')) || messages.includes('ON TRUST'))
    throw Error('AnTT refused direct module: '+messages.slice(-1200));
  const instance=new WebAssembly.Instance(build.module);
  return {exports:instance.exports,receipt:{declarations:count,sourceSha256:build.sourceSha256,
    wasmSha256:build.wasmSha256,proofSha256:hash(proof),modelSha256:hash(model)}};
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const [kit,model,file,name,x,y]=process.argv.slice(2);
  if(!y) throw Error('usage: checked.mjs rattle.mjs Model.antt library.rt export a b');
  process.env.RATTLE_ANTT_PROFILE='compact';
  const result=await checked(await import(pathToFileURL(resolve(kit))),readFileSync(model,'utf8'),readFileSync(file,'utf8'));
  if(!Object.hasOwn(result.exports,name)) throw Error('unknown export');
  console.log(JSON.stringify({...result.receipt,result:String(BigInt.asUintN(64,result.exports[name](u64(x),u64(y))))}));
}
