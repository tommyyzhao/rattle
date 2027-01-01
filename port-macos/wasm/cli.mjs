// SPDX-License-Identifier: Apache-2.0
import {existsSync,writeFileSync,readFileSync as read,renameSync,realpathSync,rmSync,readdirSync,statSync,mkdirSync,readSync,writeSync} from 'node:fs';
import {basename,join,resolve} from 'node:path';
import {randomUUID,createHash} from 'node:crypto';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {isMainThread} from 'node:worker_threads';
import {once} from 'node:events';
import {doctor,createCompiler,runProgram} from './api.mjs';
import {checkProof,admittedCount,proofAssets,proofFlags} from './proof.mjs';
import {execute,programModule} from './host.mjs';
import {readSources,CompileError} from './compiler.mjs';
import {selfTest} from './self-test.mjs';
import {sample,manifest,runtime} from './.build/embedded.mjs';

const help = `Usage: node rattle.mjs COMMAND
  doctor                              Check the compiler kit and VM
  self-test                           Check builds, edits and execution
  example                             Print a complete program
  check ROOT.rt|DIR [MODULE.rt...]    Compile without linking
  prove FILE.antt                     Check an AnTT module with the optional checker
  compile [--proof FILE.antt] ROOT.rt|DIR OUTPUT.wasm [MODULE.rt...]
  replay SHA256 FILE.antt ROOT.rt|DIR OUTPUT.wasm [MODULE.rt...]
  run [--stdin] [--dir PATH] [--tcp NAME=IP:PORT] APP.wasm|ROOT.rt|DIR [args...]
  serve                               Read one JSON request per line
A directory must contain main.rt. Use only trusted sources and applications.
Use --stdin to stream standard input and output while the program is running.
Set RATTLE_CACHE to a private directory to reuse unchanged CLI builds.
--dir mounts regular files at /work and --tcp grants one /net/NAME stream.
--proof checks a separate AnTT file before compiling. It does not verify the executable.`;

function publish(file, bytes) {
  const temp = file+'.'+randomUUID()+'.tmp';
  try {
    writeFileSync(temp,bytes,{flag:'wx'});
    renameSync(temp,file);
  } finally {
    rmSync(temp,{force:true});
  }
}

function readProject(file, modules) {
  if (!statSync(file).isDirectory()) return [basename(file),readSources(file,modules)];
  if (modules.length) throw Error('supply either a project directory or an explicit list of modules');
  const files = [];
  function visit(dir) {
    for (const entry of readdirSync(dir,{withFileTypes:true})) {
      if (entry.name.startsWith('.') || entry.name === 'node_modules') continue;
      const full = join(dir,entry.name);
      if (entry.isDirectory()) visit(full);
      if (entry.isFile() && entry.name.endsWith('.rt')) files.push(full);
    }
  }
  visit(file);
  const main = join(file,'main.rt');
  if (!files.includes(main)) throw Error('expected main.rt in '+file);
  return ['main.rt',readSources(main,files.filter(f=>f!==main))];
}

// One atomic entry per root, even across a long sequence of edits.
// The CLI itself includes the kit manifest, VM, build flags and host ABI.
// Never use this cache for check, failed builds or compiler diagnostics.
function buildProject(file, root, sources, check) {
  const build = createCompiler({warm:false});
  const dir = process.env.RATTLE_CACHE;
  if (!dir || check || process.env.RATTLE_SLOW) return build(root,sources,{check});
  const hash = bytes => createHash('sha256').update(bytes).digest('hex');
  const key = hash(JSON.stringify([hash(read(new URL(import.meta.url))),root,
    Object.keys(sources).sort().map(name=>[name,hash(sources[name])])]));
  const dest = join(dir,hash(resolve(file))+'.rattle-cache');
  if (existsSync(dest)) {
    const entry = read(dest);
    const wasm = entry.subarray(128);
    if (entry.toString('latin1',0,64) === key &&
        hash(wasm) === entry.toString('latin1',64,128) && WebAssembly.validate(wasm)) {
      if (process.env.RATTLE_TRACE) console.error('cache hit',file);
      return {wasm};
    }
  }
  const result = build(root,sources);
  if (!result.stderr) {
    mkdirSync(dir,{recursive:true,mode:0o700});
    publish(dest,Buffer.concat([Buffer.from(key+hash(result.wasm)),result.wasm]));
  }
  return result;
}

function response(build, request) {
  const {op,root='main.rt',sources,args,stdin} = request;
  if (!['compile','run','check'].includes(op)) throw Error('expected compile, run or check');
  const {wasm,timings,stderr} = build(root,sources,{check:op==='check'});
  const result = {timings,messages:stderr};
  if (op === 'compile') result.wasm = wasm.toString('base64');
  if (op === 'run') {
    const output = runProgram(wasm,{name:basename(root,'.rt'),args,stdin});
    result.code = output.code;
    result.stdout = output.stdout.toString();
    result.stderr = output.stderr.toString();
  }
  return result;
}

async function serve() {
  const build = createCompiler();
  const lines = createInterface({input:process.stdin,crlfDelay:Infinity,terminal:false});
  for await (const line of lines) {
    let id, reply;
    try {
      const request = JSON.parse(line);
      id = request.id;
      reply = {id,ok:true,...response(build,request)};
    } catch (e) {
      reply = {id,ok:false,message:e.message,stage:e.stage,diagnostics:e.diagnostics};
    }
    if (!process.stdout.write(JSON.stringify(reply)+'\n')) await once(process.stdout,'drain');
  }
}

const proofHash = bytes => createHash('sha256').update(bytes).digest('hex');

// A build receipt records two independent observations. Only a caller's
// separately retained digest pins which inputs and verdict were intended.
function buildReceipt(root,files,wasm,proof,count) {
  const record = {
    format:1,coverage:'standalone-antt',executableProved:false,
    checker:'5cb23fd4f93b',flags:proofFlags(),assets:proofAssets.map(([name,,hash])=>[name,hash]),
    cli:proofHash(read(new URL(import.meta.url))),kit:manifest.sha256,
    root,sources:Object.keys(files).sort().map(name=>[name,proofHash(files[name])]),
    proof:proofHash(proof),admitted:count,wasm:proofHash(wasm),
  };
  return Buffer.from(JSON.stringify(record,null,2)+'\n');
}

async function main([mode,...args]) {
  if (mode === '--help' || mode === 'help' || mode == null) return console.log(help);
  if (mode === 'example') return process.stdout.write(sample);
  if (mode === 'doctor') return console.log(JSON.stringify(doctor()));
  if (mode === 'self-test') return selfTest();
  if (mode === 'serve') return serve();
  const replay = mode === 'replay';
  let proof, admitted, expected, artifact;
  if (replay) {
    const pin = args.shift();
    const output = args[2];
    if (!/^[0-9a-f]{64}$/.test(pin) || !output?.endsWith('.wasm')) throw Error(help);
    expected = read(output+'.proof.json');
    if (proofHash(expected)!==pin) throw Error('receipt does not match trusted digest');
    artifact = read(output);
    mode = 'compile';
    args.unshift('--proof');
  }
  if (mode === 'prove' || (mode === 'compile' && args[0] === '--proof')) {
    if (mode === 'compile') args.shift();
    const file = args.shift();
    if (!file?.endsWith('.antt') || (mode === 'prove' && args.length)) throw Error(help);
    proof = read(file);
    if (replay) {
      const record = JSON.parse(expected);
      const [root,files] = readProject(args[0],args.slice(2));
      if (!buildReceipt(root,files,artifact,proof,record.admitted).equals(expected))
        throw Error('receipt inputs or artifact changed');
    }
    const result = await checkProof(proof);
    process.stderr.write(result.messages);
    if (result.code || mode === 'prove') { process.exitCode=result.code; return; }
    admitted = admittedCount(result.messages);
  }
  let pipe = false;
  const options = {tcp:Object.create(null)};
  while (mode === 'run' && args[0]?.startsWith('--')) {
    const flag = args.shift();
    if (flag === '--') break;
    if (flag === '--stdin') pipe = true;
    else if (flag === '--dir' && args[0]) options.dir = args.shift();
    else if (flag === '--tcp') {
      const pair = /^([A-Za-z0-9_-]+)=(.+):(\d+)$/.exec(args.shift());
      if (!pair || options.tcp[pair[1]]) throw Error('expected --tcp NAME=IP:PORT');
      options.tcp[pair[1]] = {host:pair[2],port:Number(pair[3])};
    } else throw Error(help);
  }
  const file = args.shift();
  if (!file || !['compile','check','run'].includes(mode)) throw Error(help);
  let wasm;
  if (mode === 'run' && file.endsWith('.wasm')) {
    wasm = read(file);
  } else {
    const out = mode === 'compile' ? args.shift() : null;
    if (mode === 'compile' && !out?.endsWith('.wasm')) throw Error(help);
    const [root,files] = readProject(file,mode === 'run' ? [] : args);
    // A cache entry and its checksum could have been replaced together.
    const result = proof ? createCompiler({warm:false})(root,files)
      : buildProject(file,root,files,mode==='check');
    if (result.stderr) process.stderr.write(result.stderr);
    if (mode === 'check') return;
    wasm = result.wasm;
    if (out) {
      const receipt = proof && buildReceipt(root,files,wasm,proof,admitted);
      if (replay) {
        if (!expected.equals(receipt) || !artifact.equals(wasm))
          throw Error('replayed verdict or rebuilt Wasm differs');
        console.log('Replayed standalone AnTT check and byte-identical build');
        return;
      }
      publish(out,wasm);
      if (receipt) {
        publish(out+'.proof.json',receipt);
        console.log(proofHash(receipt));
      }
      console.error('compiled',file,'to',out,wasm.length,'bytes');
      return;
    }
  }
  const name = basename(file).replace(/\.(rt|wasm)$/,'');
  if (pipe) {
    // Guest code is synchronous. Buffered Node writes may not drain before
    // the guest blocks on its next read, so send each reply synchronously.
    process.exitCode = execute(programModule(runtime,wasm),null,[name,...args],
      new Map(),Buffer.alloc(0),{
        ...options,
        readInput:bytes=>readSync(0,bytes,0,bytes.length,null),
        writeOutput(fd,bytes) {
          let pos = 0;
          while (pos < bytes.length) {
            const sent = writeSync(fd,bytes,pos,bytes.length-pos);
            if (!sent) throw Error('short write to descriptor '+fd);
            pos += sent;
          }
        },
      });
    return;
  }
  const result = runProgram(wasm,{name,args,...options});
  process.stdout.write(result.stdout);
  process.stderr.write(result.stderr);
  process.exitCode = result.code;
}

if (isMainThread && !process.env.RATTLE_ANTT_CHILD && process.argv[1] && existsSync(process.argv[1]) && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e=>{
    if (e instanceof CompileError) process.stderr.write(e.stderr);
    else console.error('rattle:',e.message);
    process.exitCode = e instanceof CompileError ? e.code : 2;
  });
}
