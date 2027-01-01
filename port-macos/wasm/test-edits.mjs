// SPDX-License-Identifier: Apache-2.0
// Share the native team's source generator. Compare complete packages and
// diagnostics before checking both execution paths against a word oracle.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {resolve} from 'node:path';
import {pathToFileURL,fileURLToPath} from 'node:url';
import test from 'node:test';

const {createCompiler,CompileError,runProgram}=await import(pathToFileURL(
  resolve(process.env.RATTLE_DIST??'.build/dist','rattle.mjs')));
const cases=JSON.parse(execFileSync('python3',['-c',`
import json, runpy
bench = runpy.run_path('bench-words.py')
print(json.dumps([(case, bench['sources']('rattle', name, caller, bonus, data), error,
                   None if error else sum(len(w)**2 + bonus for w in data.split()))
                  for case, name, caller, bonus, data, error in bench['edits'](1)]))
`],{cwd:fileURLToPath(new URL('../linux-arm64/',import.meta.url)),encoding:'utf8'}));

test('two-module edits match cold compilation, diagnostics and word scores',t=>{
  const warm=createCompiler(), cold=createCompiler({warm:false});
  assert.deepEqual(cases.map(c=>c[0]),['body','unchanged','rename','caller','type','repair','input']);
  for(const [edit,sources,error,score] of cases) {
    if(error) {
      let diagnostic;
      for(const build of [cold,warm]) {
        assert.throws(()=>build('main.rt',sources),e=>{
          assert.ok(e instanceof CompileError);
          assert.equal(e.stage,'object');
          assert.ok(e.stderr.includes(error),e.stderr);
          assert.ok(e.diagnostics.some(d=>d.severity==='error' &&
            d.file===(edit==='rename'?'main.rt':'words.rt')),e.stderr);
          diagnostic??=e.stderr;
          assert.equal(e.stderr,diagnostic);
          return true;
        });
      }
    } else {
      const reference=cold('main.rt',sources);
      const actual=warm('main.rt',sources);
      assert.equal(Boolean(actual.timings.cached),edit==='unchanged');
      if(!['body','unchanged'].includes(edit)) assert.ok(actual.timings.restored);
      assert.equal(actual.stderr,reference.stderr);
      assert.ok(actual.wasm.equals(reference.wasm),edit+' changed package bytes');
      for(const fast of [false,true]) {
        const result=runProgram(actual.wasm,{fast});
        assert.equal(result.code,0);
        assert.equal(result.stderr.length,0);
        assert.equal(result.stdout.toString(),score+'\n');
      }
    }
    t.diagnostic(edit+' '+(error??score));
  }
});
