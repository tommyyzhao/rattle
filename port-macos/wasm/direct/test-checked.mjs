// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {obligations,checked} from './checked.mjs';
import {compileDirect} from './direct.mjs';

const [dir,path,kitFile]=process.argv.slice(2);
const model=readFileSync(path,'utf8');
const source=readFileSync(join(dir,'library.rt'),'utf8');
const build=compileDirect(source);
assert.deepEqual(build.wasm,readFileSync(join(dir,'library.wasm')));
writeFileSync(join(dir,'portable.antt'),obligations(model,source,build),{flag:'wx'});
if(kitFile) {
  process.env.RATTLE_ANTT_PROFILE='compact';
  const kit=await import(pathToFileURL(resolve(kitFile)));
  await assert.rejects(checked(kit,model+' ',source),/unreviewed/);
  const {exports,receipt}=await checked(kit,model,source);
  assert.equal(exports.leaf_7(-1n,1n),0n);
  console.log(receipt);
  // One valid but wrong single-export image for each independent link.
  const src=source.split('\n\n')[0]+'\n';
  const original=compileDirect(src);
  const wrong=compileDirect(src.replace('{ a }','{ b }'));
  assert.ok(WebAssembly.validate(wrong.wasm));
  for(const [name,text,input] of [
    ['check_0',src,{...wrong,terms:original.terms}],
    ['source_0',src.replace('{ a }','{ b }'),original],
    ['image_bytes',src,{...original,wasm:wrong.wasm}],
  ]) {
    const {messages,code}=await kit.checkProof(obligations(model,text,input));
    assert.equal(code,1,messages.slice(-800));
    assert.match(messages,/29 declaration\(s\) admitted, 1 rejected, 0 with holes/);
    assert.ok(messages.split('\n').some(line=>/NoProofFound|TypeMismatch/.test(line)&&line.includes('`'+name+'`')),messages.slice(-1000));
    console.log('rejected',name);
  }
}
