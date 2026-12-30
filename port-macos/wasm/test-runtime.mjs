// SPDX-License-Identifier: Apache-2.0
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {once} from 'node:events';
import {existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync,symlinkSync,linkSync,unlinkSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';

const dist = resolve(process.env.RATTLE_DIST ?? '.');
const cli = join(dist,'rattle.mjs');
const {createCompiler,createWorker,runProgram} = await import(pathToFileURL(cli));
const build = createCompiler();
const source = name=>readFileSync(new URL(name+'.rt',import.meta.url));
function app(name) {
  const {wasm,timings} = build('main.rt',{'main.rt':source(name)});
  console.log(name,wasm.length,timings);
  return wasm;
}

test('spawn, nested join, mutex contention, and exit',()=>{
  for (const [name, expected] of [['threads', '42 9\n'], ['mutex', '6000\n']]) {
    const bytes = app(name);
    for (const fast of [true,false]) {
      const result = runProgram(bytes,{fast});
      assert.equal(result.code,0,result.stderr.toString());
      assert.equal(result.stdout.toString(),expected);
    }
  }
});

test('two processes share only granted files, and a named TCP stream handles short reads',async t=>{
  const bytes = app('io');
  const dir = mkdtempSync(join(tmpdir(),'rattle-mount-'));
  t.after(()=>rmSync(dir,{force:true,recursive:true}));
  const module = join(dir,'app.wasm');
  const hello = join(dir,'hello');
  writeFileSync(module,bytes);
  const run = (...args)=>spawnSync(process.execPath,[cli,'run',...args],{encoding:'utf8',timeout:30000});
  const write=run('--dir',dir,module,'write');
  assert.equal(write.status,0,write.stderr);
  assert.equal(readFileSync(hello,'utf8'),'hello');
  assert.notEqual(run(module,'read').status,0);
  const read=run('--dir',dir,module,'read');
  assert.equal(read.status,0,read.stderr);
  assert.equal(read.stdout,'hello\n');
  assert(!existsSync(hello));
  for (const link of [symlinkSync,linkSync]) {
    link(module,hello);
    assert.notEqual(run('--dir',dir,module,'read').status,0);
    unlinkSync(hello);
  }
  assert.deepEqual(readFileSync(module),bytes);
  assert.notEqual(run(module,'echo').status,0);
  const server = createServer(socket=>{
    let received='';
    socket.on('data',data=>{
      received+=data.toString();
      if (received.length<5) return;
      assert.equal(received,'hello');
      socket.write('HE');
      setTimeout(()=>socket.end('LLO'),30);
    });
  });
  t.after(()=>server.close());
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  const worker = createWorker();
  t.after(()=>worker.close());
  const endpoint = {host:'127.0.0.1',port:server.address().port};
  const output = await worker.run(bytes,{tcp:{echo:endpoint},args:['echo'],timeout:30000});
  assert.equal(output.code,0,output.stderr.toString());
  assert.equal(output.stdout.toString(),'HELLO\n');
});

test('repeated paths, side exits and guest budgets',()=>{
  const bytes=app('bench');
  for (const n of [0,1023,1024,1025,7777,37079]) {
    let x=(1n<<64n)-1n;
    const args=[String(n),String(x)];
    for (let j=0; j<n; j++) x=BigInt.asUintN(64,x*6364136223846793005n+7n+13n*BigInt(j));
    const actual=runProgram(bytes,{args});
    assert.equal(actual.code,0,actual.stderr.toString());
    assert.equal(actual.stdout.toString(),x+'\n');
  }
  for (const fast of [false,true])
    assert.throws(()=>runProgram(bytes,{fast,args:['10000000','13'],instructions:50_000_000n}),/budget/);
  if (process.env.BENCH_OUTPUT) writeFileSync(process.env.BENCH_OUTPUT,bytes);
});
