// SPDX-License-Identifier: Apache-2.0
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdtempSync,readFileSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import test from 'node:test';

const cli = join(resolve(process.env.RATTLE_DIST ?? '.'),'rattle.mjs');
const hash = bytes=>createHash('sha256').update(bytes).digest('hex');
test('receipt binds source, standalone proof, checker, compiler and executable',t=>{
  const dir = mkdtempSync(join(tmpdir(),'rattle-replay-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const run = (...argv)=>{
    const child = spawnSync(process.execPath,[cli,...argv],{cwd:dir,encoding:'utf8',timeout:300000});
    assert.ifError(child.error);
    assert.equal(child.signal,null);
    return child;
  };
  const src = join(dir,'main.rt'), mod = join(dir,'math.rt');
  const proof = join(dir,'sum.antt'), out = join(dir,'main.wasm'), receipt = out+'.proof.json';
  writeFileSync(src,'mod math;\n#[unconfined]\nfn main() { println!("{}", math::answer()); }\n');
  writeFileSync(mod,'pub fn answer() -> u64 { 42u64 }\n');
  writeFileSync(proof,readFileSync(new URL('sum.antt',import.meta.url)));
  const args = ['sum.antt','main.rt','main.wasm','math.rt'];
  const first = run('compile','--proof',...args);
  assert.equal(first.status,0,first.stderr);
  const pin = first.stdout.trim(), original = readFileSync(receipt);
  assert.equal(hash(original),pin);
  const record = JSON.parse(original);
  assert.equal(record.executableProved,false);
  assert.equal(record.admitted,1);
  assert.equal(record.sources.length,2);
  const ok=run('replay',pin,...args);
  assert.equal(ok.status,0,ok.stderr);
  assert.match(ok.stdout,/byte-identical/);
  assert.equal(run('run','main.wasm').stdout,'42\n');
  function reject(reason) {
    const result=run('replay',pin,...args);
    assert.equal(result.status,2,result.stderr);
    assert.match(result.stderr,reason);
  }
  for (const file of [src,mod,proof,out]) {
    const old=readFileSync(file);
    const changed=Buffer.concat([old,Buffer.from('\n')]);
    writeFileSync(file,changed);
    reject(/inputs or artifact changed/);
    if (file===out) {
      writeFileSync(receipt,JSON.stringify({...record,wasm:hash(changed)},null,2)+'\n');
      reject(/trusted digest/);
      writeFileSync(receipt,original);
    }
    writeFileSync(file,old);
  }
  for (const patch of [{admitted:0},{checker:'stale'},{executableProved:true}]) {
    writeFileSync(receipt,JSON.stringify({...record,...patch},null,2)+'\n');
    reject(/trusted digest/);
  }
});
