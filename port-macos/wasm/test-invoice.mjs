// SPDX-License-Identifier: Apache-2.0
// Use the same edits and independent integer oracle as linux-arm64.
// This is a functional comparison. Keep timings separate from native runs.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';

const kit=resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs');
const {createCompiler,CompileError,runProgram}=await import(pathToFileURL(kit));
const local=new URL('linux-arm64/',import.meta.url);
const native=existsSync(local)?local:new URL('../linux-arm64/',import.meta.url);
const render=`
import invoice_workload as w, json, sys
for case, name, caller, rate, data, error in w.edits(int(sys.argv[1])):
    files = w.sources("rattle", name, caller, rate, data)
    print(json.dumps([case, files, error, None if error else w.oracle(data, rate)]))
`;

test('four-module invoice edits through a persistent Wasm compiler',t=>{
  const build=createCompiler();
  const cold=process.env.RATTLE_COMPARE_COLD==='1'?createCompiler({warm:false}):undefined;
  let previous, first;
  for(const round of [0,1]) {
    const rows=execFileSync('python3',['-B','-c',render,String(round)],{
      cwd:native,encoding:'utf8',
    }).trim().split('\n').map(line=>JSON.parse(line));
    assert.deepEqual(rows.map(row=>row[0]),['body','unchanged','rename','caller','type','repair','invalid-row','input']);
    for(const [name,files,error,expected] of rows) {
      if(previous) assert.equal(Object.keys(files).filter(k=>previous[k]!==files[k]).length,name==='unchanged'?0:1);
      previous=files;
      if(error) {
        let diagnostics;
        for(const compile of cold?[cold,build]:[build]) assert.throws(()=>compile('main.rt',files),e=>{
          assert.ok(e instanceof CompileError);
          assert.ok(e.stderr.includes(error),e.stderr);
          diagnostics??=e.stderr;
          assert.equal(e.stderr,diagnostics);
          const file=name==='rename'?'invoice.rt':'pricing.rt';
          assert.ok(e.diagnostics.some(d=>d.file===file && d.severity==='error'),e.stderr);
          return true;
        });
        t.diagnostic(round+' '+name+' rejected '+error);
        continue;
      }
      const {wasm,timings,stderr}=build('main.rt',files);
      if(cold) {
        const reference=cold('main.rt',files);
        assert.deepEqual(wasm,reference.wasm);
        assert.equal(stderr,reference.stderr);
      }
      assert.equal(Boolean(timings.cached),name==='unchanged');
      if(name==='body') first=wasm;
      if(name==='unchanged') assert.deepEqual(wasm,first);
      let instructions=0;
      for(const fast of [false,true]) {
        const result=runProgram(wasm,{fast,profile:true});
        assert.equal(result.code,0,result.stderr.toString());
        assert.equal(result.stdout.toString(),expected+'\n');
        assert.equal(result.stderr.length,0);
        assert.equal(result.stats.instructions>0,fast);
        instructions+=result.stats.instructions;
      }
      t.diagnostic([round,name,expected,instructions,createHash('sha256').update(wasm).digest('hex')].join(' '));
    }
  }
});
