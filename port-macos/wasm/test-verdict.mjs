// SPDX-License-Identifier: Apache-2.0
// Inject faults at the worker boundary. The real checker is exercised
// separately in test-proof.mjs. No worker here can issue a valid verdict.
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,readFileSync,writeFileSync,rmSync,readdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import test from 'node:test';

test('killed, trapped and incomplete checkers cannot publish',t=>{
  const dir=mkdtempSync(join(tmpdir(),'rattle-verdict-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const src=readFileSync(join(resolve(process.env.RATTLE_DIST??'.'),'rattle.mjs'),'utf8');
  const marker="if (process.env.RATTLE_ANTT_CHILD === '1') {";
  assert(src.includes(marker));
  const cli=join(dir,'fault.mjs'), out=join(dir,'app.wasm');
  const receipt=out+'.proof.json';
  writeFileSync(out,'previous');
  writeFileSync(receipt,'original');
  writeFileSync(join(dir,'test.antt'),'-- fixture');
  for (const [fault,reason] of [
    ["process.kill(process.pid,'SIGKILL')",/SIGKILL/],
    ["throw new WebAssembly.RuntimeError('unreachable')",/unreachable/],
    ["writeFileSync(join(root,'status'),''); process.exit(0)",/missing AnTT exit status/],
    ["writeFileSync(join(root,'messages'),'truncated'); writeFileSync(join(root,'status'),'0'); process.exit(0)",/incomplete AnTT obligations/],
  ]) {
    const injected=marker+"\n{ const root=process.env.RATTLE_ANTT_ROOT; "+fault+"; }";
    writeFileSync(cli,src.replace(marker,injected));
    const result=spawnSync(process.execPath,[cli,'compile','--proof','test.antt','unused.rt','app.wasm'],
      {cwd:dir,encoding:'utf8',env:{...process.env,TMPDIR:dir},timeout:10000});
    assert.equal(result.status,2,result.stderr);
    assert.match(result.stderr,reason);
    assert.equal(readFileSync(out,'utf8'),'previous');
    assert.equal(readFileSync(receipt,'utf8'),'original');
    assert.deepEqual(readdirSync(dir).filter(n=>n.startsWith('rattle-antt-')),[]);
  }
});
