// SPDX-License-Identifier: Apache-2.0
import {spawnSync} from 'node:child_process';
import {join,resolve} from 'node:path';
import {tmpdir} from 'node:os';
import {mkdtempSync,writeFileSync,rmSync,readdirSync,readFileSync} from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

test('cross-process CLI cache validates the kit, sources and artifact',t=>{
  const project = mkdtempSync(join(tmpdir(),'rattle-project-'));
  t.after(()=>rmSync(project,{recursive:true,force:true}));
  const cache = join(project,'.cache');
  const env = {...process.env,RATTLE_CACHE:cache,RATTLE_TRACE:'1'};
  delete env.RATTLE_SLOW;
  const cli = resolve(process.env.RATTLE_DIST ?? '.build/dist','rattle.mjs');
  function run() {
    const start = performance.now();
    const result = spawnSync(process.execPath,[cli,'run',project],{env,timeout:400000,encoding:'utf8'});
    t.diagnostic('CLI run '+Math.round(performance.now()-start)+' ms');
    return result;
  }
  writeFileSync(join(project,'main.rt'),'mod value; fn main() { println!("{}", value::get()); }');
  const module = join(project,'value.rt');
  writeFileSync(module,'pub fn get() -> u64 { 4 }');
  const first = run();
  assert.equal(first.status,0,first.stderr);
  assert.equal(first.stdout,'4\n');
  const hit = run();
  assert.match(hit.stderr,/cache hit/);
  assert.equal(hit.stdout,'4\n');
  const entry = join(cache,readdirSync(cache)[0]);
  const bytes = readFileSync(entry);
  writeFileSync(entry,bytes.subarray(0,bytes.length-2));
  const repaired = run();
  assert.equal(repaired.status,0,repaired.stderr);
  assert.doesNotMatch(repaired.stderr,/cache hit/);
  assert.deepEqual(readFileSync(entry),bytes);
  writeFileSync(module,'pub fn get() -> u64 { 9 }');
  const edit = run();
  assert.equal(edit.stdout,'9\n');
  assert.doesNotMatch(edit.stderr,/cache hit/);
  assert.equal(readdirSync(cache).length,1);
  writeFileSync(module,'pub fn get() -> u64 { false }');
  const bad = run();
  assert.equal(bad.status,1);
  assert.match(bad.stderr,/found .bool./);
  assert.equal(bad.stdout,'');
});
