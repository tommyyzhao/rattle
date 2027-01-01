// SPDX-License-Identifier: Apache-2.0
// Run with node --test after building the six-file distribution.
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,rmSync,copyFileSync,mkdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {spawn,spawnSync} from 'node:child_process';
import {once} from 'node:events';

const dir = resolve(process.env.RATTLE_DIST ?? '.build/dist');
const cli = join(dir,'rattle.mjs');
const {createCompiler,runProgram,CompileError,doctor} = await import(pathToFileURL(cli));
const node = (file,args,input) => spawnSync(process.execPath,[file,...args],
  {input, encoding:'utf8', timeout:400_000, maxBuffer:8<<20});
function scratch(t) {
  const temp = mkdtempSync(join(tmpdir(),'rattle-test-'));
  t.after(()=>rmSync(temp,{recursive:true,force:true}));
  return temp;
}

test('kit manifest covers all data before any module is evaluated',t=>{
  assert.equal(doctor().format,2);
  const temp = scratch(t);
  const file = join(temp,'rattle.mjs');
  copyFileSync(cli,file);
  const missing = node(file,['doctor']);
  assert.equal(missing.status,2);
  assert.match(missing.stderr,/data0\.mjs/);
  writeFileSync(join(temp,'data0.mjs'),'throw Error("not data");');
  const altered = node(file,['doctor']);
  assert.equal(altered.status,2);
  assert.match(altered.stderr,/data mismatch in data0\.mjs/);
});

test('source session resets guest memory and preserves only valid state',async t=>{
  const build = createCompiler();
  const root = 'main.rt';
  const sources = {
    [root]: `mod math;
#[unconfined]
fn main() -> std::process::ExitCode {
    let mut line = String::new();
    std::io::stdin().read_line(&mut line).unwrap();
    let mut args = std::env::try_args().unwrap();
    args.next();
    println!("{} {} {}", args.next().unwrap(), math::value(), line.len());
    eprintln!("done");
    std::process::ExitCode::from(7u8)
}
`,
    'math.rt':'pub fn value() -> u64 { 42 }\n',
  };
  for (const bad of ['../file.rt','/file.rt','./file.rt','a//b.rt','a/../b.rt','core.rti']) {
    assert.throws(()=>build(root,{...sources,[bad]:''}),/relative .rt path/);
  }
  const first = build(root,sources);
  t.diagnostic(JSON.stringify(first.timings));
  const wasm = Buffer.from(first.wasm);
  function verify(program,x) {
    const result = runProgram(program,{args:['🌲'],stdin:'é\nignored'});
    assert.equal(result.code,7);
    assert.equal(result.stdout.toString(),'🌲 '+x+' 3\n');
    assert.equal(result.stderr.toString(),'done\n');
  }
  verify(wasm,42);
  first.wasm.fill(0);
  const hit = build(root,sources);
  assert(hit.timings.cached);
  assert.deepEqual(hit.wasm,wasm);
  assert.throws(()=>runProgram(wasm,{args:['a\0b']}),/invalid argument/);
  assert.throws(()=>runProgram(wasm,{args:['a'],maxOutput:2}),/output limit/);
  assert.throws(()=>runProgram(wasm,{args:['a'],maxMemory:1}),/memory limit/);
  assert.throws(()=>runProgram(wasm,{instructions:1n}),/budget|guest fault/);
  assert.throws(()=>build(root,{[root]:sources[root]}),CompileError);
  assert.throws(()=>build(root,{...sources,'math.rt':'pub fn value() -> u64 { false }'}),error=>{
    assert(error instanceof CompileError);
    assert.equal(error.diagnostics[0].file,'math.rt');
    assert.equal(error.diagnostics[0].line,1);
    return true;
  });
  const edited = build(root,{...sources,'math.rt':'pub fn value() -> u64 { 73 }'});
  assert(edited.timings.restored);
  t.diagnostic(JSON.stringify(edited.timings));
  verify(edited.wasm,73);
  const reverted = build(root,sources);
  assert(reverted.timings.restored);
  assert.deepEqual(reverted.wasm,wasm);
  const temp = scratch(t);
  const app = join(temp,'app.wasm');
  writeFileSync(app,wasm);
  const onlyCLI = join(temp,'rattle.mjs');
  copyFileSync(cli,onlyCLI);
  const r = node(onlyCLI,['run','--stdin',app,'🌲'],'é\n');
  assert.equal(r.status,7);
  assert.equal(r.stdout,'🌲 42 3\n');
  assert.equal(r.stderr,'done\n');
  // This program reads just one line. It must exit even if the writer
  // keeps its pipe open, as a long-lived client would.
  const child = spawn(process.execPath,[onlyCLI,'run','--stdin',app,'🌲'],{timeout:10_000});
  const out = [], err = [];
  child.stdout.on('data',chunk=>out.push(chunk));
  child.stderr.on('data',chunk=>err.push(chunk));
  const closed = once(child,'close');
  child.stdin.write('é\n');
  assert.deepEqual(await closed,[7,null]);
  assert.equal(Buffer.concat(out).toString(),r.stdout);
  assert.equal(Buffer.concat(err).toString(),r.stderr);
});

test('JSON lines recover from syntax and type errors, distinguish edits and hits',()=>{
  const valid = {op:'run',sources:{'main.rt':'fn main() { println!("ok"); }'}};
  const invalid = {op:'check',sources:{'main.rt':'fn main() { let a: u64 = false; }'}};
  const body = [invalid,valid,valid].map((request,id)=>JSON.stringify({id,...request})).join('\n');
  const r = node(cli,['serve'],'{\n'+body+'\n');
  assert.equal(r.status,0,r.stderr);
  const [parse,error,run,hit] = r.stdout.trim().split('\n').map(line=>JSON.parse(line));
  assert.equal(parse.ok,false);
  assert.equal(error.id,0);
  assert.equal(error.ok,false);
  assert.equal(error.diagnostics[0].column,26);
  assert.equal(run.ok,true,run.message);
  assert.equal(run.stdout,'ok\n');
  assert.equal(run.timings.restored,true);
  assert.equal(hit.timings.cached,true);
  assert.equal(hit.id,2);
});

test('failed project build leaves the previous file intact',t=>{
  const project = scratch(t);
  mkdirSync(join(project,'nested'));
  writeFileSync(join(project,'main.rt'),'mod nested { pub mod helper; } fn main() {}');
  writeFileSync(join(project,'nested','helper.rt'),'pub fn f() -> u64 { false }');
  const app = join(project,'app.wasm');
  writeFileSync(app,'previous');
  const r = node(cli,['compile',project,app]);
  assert.equal(r.status,1,r.stderr);
  assert.match(r.stderr,/nested\/helper.rt/);
  assert.match(r.stderr,/found .bool./);
  assert.equal(readFileSync(app,'utf8'),'previous');
});

test('in-memory hits require the same root, mode, paths and private source bytes',()=>{
  const build=createCompiler();
  const root='main.rt', other='other.rt';
  const source='fn main() { println!("42"); }';
  const bytes=Buffer.from(source);
  const files={[root]:bytes,[other]:source};
  const first=build(root,files);
  assert.ok(!first.timings.cached);
  first.wasm.fill(0);
  bytes[bytes.indexOf('2')]=51;
  const hit=build(root,{[other]:Buffer.from(source),[root]:source});
  assert.ok(hit.timings.cached);
  assert.equal(runProgram(hit.wasm).stdout.toString(),'42\n');
  const changed=build(root,files);
  assert.ok(!changed.timings.cached);
  assert.equal(runProgram(changed.wasm).stdout.toString(),'43\n');
  assert.throws(()=>build(root,{[root]:'fn main() { let x: u64 = false; }'}),CompileError);
  assert.ok(build(root,files).timings.cached);
  const switched=build(other,files);
  assert.ok(!switched.timings.cached);
  assert.equal(runProgram(switched.wasm).stdout.toString(),'42\n');
  const renamed={[other]:source,'extra.rt':bytes};
  assert.ok(!build(other,renamed).timings.cached);
  assert.ok(!build(other,{[other]:source}).timings.cached);
  const old=process.env.RATTLE_SLOW;
  try {
    if(old) delete process.env.RATTLE_SLOW;
    else process.env.RATTLE_SLOW='1';
    const checked=build(other,{[other]:source},{check:true});
    assert.ok(!checked.timings.cached);
    assert.equal(checked.wasm,undefined);
  } finally {
    if(old===undefined) delete process.env.RATTLE_SLOW;
    else process.env.RATTLE_SLOW=old;
  }
});
