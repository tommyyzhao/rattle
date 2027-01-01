// SPDX-License-Identifier: Apache-2.0
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,readFileSync,writeFileSync,rmSync,copyFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';

const cli = join(resolve(process.env.RATTLE_DIST ?? '.'),'rattle.mjs');
const {checkProof}=await import(pathToFileURL(cli));
const source = readFileSync(new URL('sum.antt',import.meta.url),'utf8');
test('actual AnTT module, false equality, hole and failed publishing gate',async t=>{
  await assert.rejects(checkProof(source,{timeout:1}),/timed out/);
  await assert.rejects(checkProof('-- no declarations\n'),/missing or incomplete/);
  const ok = await checkProof(source);
  assert.equal(ok.code,0,ok.messages);
  assert.match(ok.messages,/1 declaration\(s\) admitted, 0 rejected, 0 with holes/);
  if (process.env.RATTLE_ANTT_PROFILE==='compact') assert.doesNotMatch(ok.messages,/ON TRUST/);
  const hole = await checkProof(source.replace('= refl','= ?'));
  assert.equal(hole.code,1,hole.messages);
  assert.match(hole.messages,/1 with holes/);
  const dir = mkdtempSync(join(tmpdir(),'rattle-proof-test-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const bad = join(dir,'bad.antt');
  const dest = join(dir,'app.wasm');
  writeFileSync(bad,source.replace('42','43'));
  writeFileSync(dest,'previous build');
  const child = spawnSync(process.execPath,[cli,'compile','--proof',bad,'unused.rt',dest],
    {encoding:'utf8',timeout:200000});
  assert.equal(child.status,1,child.stderr||String(child.error ?? child.signal));
  assert.match(child.stderr,/1 rejected/);
  assert.equal(readFileSync(dest,'utf8'),'previous build');
  const file=join(dir,'rattle.mjs');
  copyFileSync(cli,file);
  await assert.rejects((await import(pathToFileURL(file))).checkProof(source),/missing optional/);
  writeFileSync(join(dir,'antt0.mjs'),'throw Error("never execute data")');
  await assert.rejects((await import(pathToFileURL(file))).checkProof(source),/bad AnTT data/);
});
