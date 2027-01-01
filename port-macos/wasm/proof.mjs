// SPDX-License-Identifier: Apache-2.0
// Published AnTT checker and library. No native fallback or shell invocation.
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {closeSync,mkdirSync,mkdtempSync,openSync,readFileSync as read,rmSync,writeFileSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {gunzipSync} from 'node:zlib';
import {partURL} from './.build/embedded.mjs';

// The smaller arena forces a fresh elaboration of imports. Do not silently
// change the proof environment based on the machine running a replay.
export function proofFlags() {
  const mode = process.env.RATTLE_ANTT_PROFILE ?? 'default';
  if (mode==='default') return [];
  if (mode==='compact') return ['--arena-nodes','262144','--no-cache'];
  throw Error('unknown RATTLE_ANTT_PROFILE');
}

export const proofAssets = [
  ['antt',4,'0a8612f90975b13c1834c978095ab721275c31f125c7b31caf27132ad260bc9b'],
  ['std',2,'b5a63ced0cf271562588147f3b289b6911ee6cf6d6470bc0ac5a3cdf5bcfd820'],
];
function proofAsset([name,count,digest]) {
  const pieces = [];
  for (let i=0; i<count; i++) {
    const url = partURL(name+i+'.mjs');
    if (!existsSync(url)) throw Error('missing optional AnTT data '+name+i+'.mjs');
    const text = read(url,'utf8');
    if (!text.startsWith('export default "') || !text.endsWith('";\n'))
      throw Error('bad AnTT data format');
    pieces.push(text.slice(16,-3));
  }
  const bytes = Buffer.from(pieces.join(''),'base64');
  if (createHash('sha256').update(bytes).digest('hex') !== digest)
    throw Error('AnTT data mismatch in '+name);
  return gunzipSync(bytes,{maxOutputLength:256<<20});
}

// Mirror antt/tools/wasm/pack.mjs. Expand only authenticated assets, and
// only in this invocation's private work directory. Never reuse proof output.
function unpackLibrary(root,pack) {
  if (pack.toString('ascii',0,8) !== 'ANTTPACK') throw Error('invalid AnTT pack');
  const files = [];
  let p = 12;
  for (let i=0; i<pack.readUInt32LE(8); i++) {
    const length = pack.readUInt16LE(p);
    p += 2;
    const name = pack.toString('utf8',p,p+length);
    if (!/^(lib|cache|try)\//.test(name) || name.includes('\\') ||
        name.split('/').some(s=>!s || s === '..' || s === '.')) throw Error('invalid AnTT path');
    p += length;
    files.push([join(root,name),pack.readUInt32LE(p)]);
    p += 4;
  }
  for (const [file,length] of files) {
    mkdirSync(dirname(file),{recursive:true});
    writeFileSync(file,pack.subarray(p,p+length),{flag:'wx'});
    p += length;
  }
  if (p !== pack.length) throw Error('invalid AnTT pack length');
}

// Each check gets a fresh Node child process so the OS reclaims AnTT's
// 1 GiB Wasm linear memory and compiled code immediately after every verdict.
export async function checkProof(source,{timeout=180000}={}) {
  if (!Number.isSafeInteger(timeout) || timeout<1 || timeout>2147483647)
    throw Error('invalid AnTT timeout');
  if (typeof source !== 'string' && !(source instanceof Uint8Array)) throw Error('expected AnTT source');
  if (!source.length || Buffer.byteLength(source)>1<<20) throw Error('invalid AnTT source size');
  proofFlags();
  const root = mkdtempSync(join(tmpdir(),'rattle-antt-'));
  let child;
  try {
    writeFileSync(join(root,'source.antt'),source,{flag:'wx'});
    // Suppress optimizing compilation only in this short-lived checker.
    child = spawn(process.execPath,['--liftoff-only','--wasm-lazy-compilation',
      '--wasm-num-compilation-tasks=1',fileURLToPath(import.meta.url)],{
      env:{...process.env,RATTLE_ANTT_CHILD:'1',RATTLE_ANTT_ROOT:root},
      stdio:['ignore','ignore','pipe'],
    });
    let timedOut = false;
    const timer = setTimeout(()=>{
      timedOut = true;
      child.kill('SIGKILL');
    },timeout);
    const stderr = [];
    child.stderr.on('data',chunk=>stderr.push(chunk));
    await new Promise((resolve,reject)=>{
      child.once('error',reject);
      child.once('close',(code,signal)=>{
        if (timedOut) return reject(Error('AnTT check timed out'));
        if (code === 0) return resolve();
        const detail = Buffer.concat(stderr).toString('utf8').trim();
        const reason = 'AnTT checker exited without a verdict ('+(signal ?? code)+')';
        reject(Error(detail ? reason+': '+detail : reason));
      });
    }).finally(()=>clearTimeout(timer));
    const status = read(join(root,'status'),'utf8');
    if (!/^(0|[1-9][0-9]{0,2})$/.test(status) || Number(status)>255)
      throw Error('missing AnTT exit status');
    const code = Number(status);
    const messages = read(join(root,'messages'),'utf8');
    if (code===0) admittedCount(messages);
    return {code,messages};
  } finally {
    if (child && child.exitCode === null && child.signalCode === null) child.kill();
    rmSync(root,{recursive:true,force:true});
  }
}

export function admittedCount(messages) {
  const summary = messages.trimEnd().split('\n').at(-1);
  const match = /^try\/src\/Try\.antt: ([1-9][0-9]*) declaration\(s\) admitted, 0 rejected, 0 with holes(?:;|$)/.exec(summary);
  if (!match) throw Error('missing or incomplete AnTT obligations');
  return Number(match[1]);
}

if (process.env.RATTLE_ANTT_CHILD === '1') {
  const root = process.env.RATTLE_ANTT_ROOT;
  const checker = new WebAssembly.Module(proofAsset(proofAssets[0]));
  unpackLibrary(root,proofAsset(proofAssets[1]));
  const file = 'try/src/Try.antt';
  writeFileSync(join(root,file),read(join(root,'source.antt')),{flag:'wx'});
  const {WASI} = await import('node:wasi');
  const output = join(root,'messages');
  const fd = openSync(output,'wx');
  let code;
  try {
    const wasi = new WASI({
      version:'preview1', args:['antt','check',...proofFlags(),file],
      env:{ANTT_CACHE_DIR:'/cache',ANTT_STACK_KIB:'1100'},
      preopens:{'/':root,'/cache':join(root,'cache')},
      stdout:fd,stderr:fd,returnOnExit:true,
    });
    // Wrap WASI imports in plain JS functions so Node 22 (V8 12.4) cannot
    // take a direct Wasm->Fast-API call into uvwasi, where external memory
    // pressure can trigger MarkCompact GC without a TurboFan safepoint.
    const imports = Object.fromEntries(Object.entries(wasi.getImportObject()).map(([mod,fns])=>[
      mod,
      Object.fromEntries(Object.entries(fns).map(([k,fn])=>[k,typeof fn==='function' ? (...a)=>fn(...a) : fn])),
    ]));
    code = wasi.start(new WebAssembly.Instance(checker,imports));
  } finally { closeSync(fd); }
  if (!Number.isInteger(code)) throw Error('missing AnTT exit status');
  writeFileSync(join(root,'status'),String(code),{flag:'wx'});
  process.exit(0);
}
