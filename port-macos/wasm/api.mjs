// SPDX-License-Identifier: Apache-2.0
import {createHash} from 'node:crypto';
import {readFileSync as read,existsSync} from 'node:fs';
import {brotliDecompressSync} from 'node:zlib';
import {execute,programModule} from './host.mjs';
import {session,compareStages} from './compiler.mjs';
import {manifest,runtime,partURL} from './.build/embedded.mjs';

const digest = bytes => createHash('sha256').update(bytes).digest('hex');
let libraryBytes;
function openKit() {
  if (!libraryBytes) {
    const pieces = manifest.parts.map(({file,hash}) => {
      const content = read(partURL(file));
      if (digest(content) !== hash) throw Error('compiler data mismatch in '+file);
      // Treat uploaded data as bytes. It is never evaluated as JavaScript.
      const data = content.toString('ascii').split('"');
      if (data.length !== 3) throw Error('bad compiler data format in '+file);
      return data[1];
    });
    const kit = brotliDecompressSync(Buffer.from(pieces.join(''),'base64'),{
      maxOutputLength:manifest.bytes,
    });
    if (kit.length !== manifest.bytes || digest(kit) !== manifest.sha256)
      throw Error('compiler kit checksum mismatch');
    libraryBytes = kit;
  }
  return name => libraryBytes.subarray(...manifest.ranges[name]);
}

export function doctor() {
  openKit();
  if (!WebAssembly.validate(runtime)) throw Error('cannot validate interpreter');
  return {node:process.version,v8:process.versions.v8,platform:process.platform,
    arch:process.arch,format:manifest.format,kit:manifest.sha256,vm:digest(runtime),
    bytes:manifest.bytes,proofs:false,anttData:['antt0','antt1','antt2','antt3','std0','std1'].every(f=>existsSync(partURL(f+'.mjs')))};
}

function copySources(root,sources) {
  if (typeof root !== 'string' || !sources || typeof sources !== 'object' || Array.isArray(sources))
    throw Error('expected a root name and a map of sources');
  const files = Object.create(null);
  let total = 0;
  const names = Object.keys(sources).sort();
  if (names.length > 4096) throw Error('too many modules');
  for (const name of names) {
    const text = sources[name];
    if (typeof text !== 'string' && !(text instanceof Uint8Array))
      throw Error('expected source text or bytes for '+name);
    files[name] = Buffer.from(text);
    total += files[name].length;
    if (total > 32 << 20) throw Error('source limit exceeded');
  }
  return {files,names};
}

// Independent cold replay. The guest linker still runs with --unproved.
export function buildStages(root,sources) {
  const {files} = copySources(root,sources);
  const result = session(runtime,openKit(),{warm:false})(root,files,{stages:true});
  return {...result,root,sources:files};
}

// Compare exact caller-supplied records with a fresh build. No supplied
// intermediate goes to the guest linker or to WebAssembly.Module.
export function replayStages(root,sources,record) {
  const fresh = buildStages(root,sources);
  compareStages(fresh,record);
  return fresh.wasm;
}

// Cache a single successful artifact. Include paths and raw bytes, and frame
// the key with JSON so neither delimiters nor module order can alias inputs.
export function createCompiler({warm=true}={}) {
  const build = session(runtime,openKit(),{warm});
  let previous;
  return (root, sources, {check=false}={}) => {
    const {files,names} = copySources(root,sources);
    // copySources owns the bytes. Keep exactly one successful snapshot and
    // compare the canonical path sequence and every byte before reuse.
    const slow = Boolean(process.env.RATTLE_SLOW);
    if (warm && previous && previous.root===root && previous.slow===slow &&
        previous.names.length===names.length &&
        names.every((name,i)=>previous.names[i]===name && previous.files[name].equals(files[name]))) {
      return {wasm:check ? undefined : Buffer.from(previous.wasm),
        stderr:previous.stderr,timings:{cached:true,object:0,link:0}};
    }
    const result = build(root, files, {check});
    if (warm && result.wasm) previous = {root,slow,names,files,wasm:Buffer.from(result.wasm),stderr:result.stderr};
    return result;
  };
}

export function runProgram(bytes, {name='main',args=[],stdin='',instructions=100_000_000_000n,
  maxOutput=16<<20,maxMemory=1024**3,dir,tcp,fast=true,profile=false}={}) {
  if (!Array.isArray(args) || [name,...args].some(s=>typeof s !== 'string' || s.includes('\0')))
    throw Error('invalid argument');
  if (!(typeof stdin === 'string' || stdin instanceof Uint8Array)) throw Error('invalid stdin');
  for (const [n,limit] of [[maxOutput,64<<20],[maxMemory,2**31]]) {
    if (!Number.isSafeInteger(n) || n < 0 || n > limit) throw Error('invalid resource limit');
  }
  if (typeof instructions !== 'bigint' || instructions <= 0 || instructions > 100_000_000_000n)
    throw Error('invalid instruction budget');
  const stats = profile ? {compiled:0,entries:0,instructions:0} : undefined;
  const streams = [[],[],[]];
  const code = execute(programModule(runtime,bytes),null,[name,...args],new Map(),Buffer.from(stdin),{
    writeOutput:(fd,b)=>streams[fd].push(b),instructions,maxOutput,maxMemory,dir,tcp,fast,stats,
  });
  return {code,...(stats ? {stats} : {}), stdout:Buffer.concat(streams[1]), stderr:Buffer.concat(streams[2])};
}
