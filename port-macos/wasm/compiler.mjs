// SPDX-License-Identifier: Apache-2.0
// Mirror linux-arm64/compile-native.sh, with both steps inside Wasm.
import {readFileSync as read} from 'node:fs';
import {basename,dirname,relative} from 'node:path';
import {execute,packageProgram,checkedRuntime} from './host.mjs';

const library = 'core,os,access,heap,global,alloc,std';
const objects = library.split(',').map(s=>s+'.object');
const headers = ['core.rti','core.rtc','std.rti','std.rtc'];

export class CompileError extends Error {
  constructor(stage, code, stderr) {
    super(stderr.trim() || stage+' failed with exit '+code);
    this.name = 'CompileError';
    this.stage = stage;
    this.code = code;
    this.stderr = stderr;
    this.diagnostics = [...stderr.matchAll(/^(error|warning)(?:\[[^\]]+\])?: (.+)\n\s*--> (.+):(\d+):(\d+)/gm)]
      .map(([,severity,message,file,line,column]) =>
        ({severity,message,file:file.replace(/^\/src\//,''),line:Number(line),column:Number(column)}));
  }
}

// A session owns an immutable compiler and library kit. Only the frontend
// prefix before any access to user files may be reused across edits.
export function session(runtime, resource, {warm = true} = {}) {
  const vm = checkedRuntime(runtime);
  const front = resource('front');
  const kit = [...objects,...headers].map(s=>['/'+s,resource(s)]);
  let last, checkpoint;
  return function build(root, sources, {check = false, stages = false} = {}) {
    const files = new Map(kit);
    const name = basename(root,'.rt').replace(/[^a-zA-Z0-9_]/g,'_');
    for (const [file, text] of Object.entries(sources)) {
      if (!file.endsWith('.rt') || file.includes('\\') || file.includes('\0') ||
          file.split('/').some(part => !part || part === '.' || part === '..'))
        throw Error('expected a relative .rt path: '+file);
      files.set('/src/'+file,Buffer.from(text));
    }
    if (!files.has('/src/'+root)) throw Error('missing root source '+root);
    const timings = {};
    const messages = [];
    function step(command,...rest) {
      const argv = ['front',command,'--target','aarch64-linux',
        '--library-crates',library,'--crate-name',name,...rest];
      const start = performance.now();
      const prefix = warm && command === 'object';
      if (prefix) {
        const key = JSON.stringify([argv, Boolean(process.env.RATTLE_SLOW)]);
        if (key !== last) { last = key; checkpoint = {}; }
        timings.restored = Boolean(checkpoint.saved);
      }
      const code = execute(vm,front,argv,files,Buffer.alloc(0),{
        checkpoint: prefix ? checkpoint : undefined,
        writeOutput: (_, bytes) => messages.push(bytes),
      });
      timings[command] = Math.round(performance.now() - start);
      if (code) throw new CompileError(command,code,Buffer.concat(messages).toString());
    }
    // The bodies command checks the same root independently. Object generation
    // reopens source. Never supply the MIR dump to the linker as an input.
    const options = ['--checks',name,'--lossy-casts',name,
      '--interface','core.rti','--codegen-interface','core.rtc',
      '--interface','std.rti','--codegen-interface','std.rtc'];
    const output = path => {
      const bytes = files.get(path);
      if (!bytes?.length) throw Error('missing compiler output '+path);
      return Buffer.from(bytes);
    };
    let bodies;
    if (stages) {
      if (warm || check) throw Error('stage capture requires a cold build');
      step('bodies',...options,
        '--output','app.rtb','/src/'+root);
      bodies = output('/app.rtb');
      files.delete('/app.rtb');
    }
    step('object','--baseline',...options,
      '--output','app.object','/src/'+root);
    const object = stages && output('/app.object');
    if (stages) checkVersions(bodies,object,objects.map(resource));
    let wasm;
    if (!check) {
      step('link','--unproved','--output','program',...objects,'app.object');
      wasm = packageProgram(runtime,files.get('/program'));
    }
    const result = {wasm,timings,stderr:Buffer.concat(messages).toString()};
    if (stages) {
      if (!object.equals(files.get('/app.object'))) throw Error('link changed app.object');
      return {...result,bodies,object,elf:output('/program')};
    }
    return result;
  };
}

export function readSources(source, modules) {
  const sources = Object.create(null);
  for (const file of [source,...modules]) {
    const name = relative(dirname(source),file);
    if (name.startsWith('../') || !name.endsWith('.rt')) throw Error('expected .rt below source directory');
    if (name in sources) throw Error('duplicate source '+name);
    sources[name] = read(file);
  }
  return sources;
}

export function compile(runtime,resource,source,modules) {
  const build = session(runtime,resource,{warm:false});
  const {wasm,stderr} = build(basename(source),readSources(source,modules));
  if (stderr) process.stderr.write(stderr);
  return wasm;
}

// compiler/encoding/src/checksum.rt, for the short version envelopes.
// The opaque version values themselves are compared byte for byte.
function versionChecksum(payload) {
  const initial=0x8f3ad52c69e41b7dn;
  const word=x=>BigInt.asUintN(64,x);
  const mix=(state,value)=>{
    const v=state^word(value*0xd6b14c937e25a8f7n);
    return word(((v<<29n)|(v>>35n))*initial);
  };
  const padded=Buffer.alloc(payload.length+32-payload.length%32);
  payload.copy(padded);
  const lanes=Array(4).fill(initial);
  for(let i=0;i<padded.length;i+=8) {
    const lane=(i/8)%4;
    lanes[lane]=mix(lanes[lane],padded.readBigUInt64LE(i));
  }
  return lanes.reduce(mix,BigInt(payload.length));
}

// cli/header and backend/link/versions encode two lists of (Name,u64).
// Keep names as bytes. Lengths use one byte or 255 followed by a u32.
function stageHeader(bytes,kind) {
  const end=bytes.indexOf(10);
  if(end<0 || end+9>bytes.length) throw Error('missing '+kind+' header');
  const match=/^rattle ([^ ]+) ([^ ]+)$/.exec(bytes.toString('latin1',0,end));
  if(!match || match[2]!==kind) throw Error('wrong compiler stage '+kind);
  const size=Number(bytes.readBigUInt64LE(end+1));
  if(size<10 || size>=bytes.length-end-9) throw Error('bad versions length');
  const body=bytes.subarray(end+9,end+9+size-8);
  if(versionChecksum(body)!==bytes.readBigUInt64LE(end+9+body.length))
    throw Error('bad versions checksum');
  let at=0;
  function length() {
    const tag=body.readUInt8(at++);
    if(tag<255) return tag;
    const n=body.readUInt32LE(at);
    at+=4;
    if(n<255) throw Error('noncanonical version length');
    return n;
  }
  function list() {
    const rows=[];
    const count=length();
    for(let i=0;i<count;i++) {
      const n=length();
      if(at+n+8>body.length) throw Error('truncated version');
      rows.push(body.toString('hex',at,at+n+8));
      at+=n+8;
    }
    return rows;
  }
  const own=list(),used=list();
  if(at!==body.length) throw Error('trailing version bytes');
  return {compiler:match[1],own,used};
}

// front.rt adds versions for all and exported bodies after the two
// interface versions. Only the interface versions occur in the object.
export function checkVersions(bodies,object,dependencies) {
  const a=stageHeader(bodies,'bodies'), b=stageHeader(object,'object');
  if(a.compiler!==b.compiler || a.own.length!==4 || b.own.length!==2 ||
     b.own.some((v,i)=>a.own[i]!==v) || a.used.length!==b.used.length ||
     a.used.some((v,i)=>b.used[i]!==v)) throw Error('body and object versions differ');
  const provided=new Set();
  for(const bytes of dependencies) {
    const lib=stageHeader(bytes,'object');
    if(lib.compiler!==a.compiler) throw Error('library compiler differs');
    for(const v of lib.own) provided.add(v);
  }
  if(b.used.some(v=>!provided.has(v))) throw Error('missing library version');
}

export function compareStages(fresh,record) {
  if (fresh.root!==record?.root) throw Error('root differs');
  const expected = Object.keys(fresh.sources).sort();
  const supplied = Object.keys(record.sources).sort();
  if (supplied.length!==expected.length || expected.some((file,i)=>
      supplied[i]!==file || !fresh.sources[file].equals(record.sources[file])))
    throw Error('sources differ');
  for (const stage of ['bodies','object','elf','wasm']) {
    if (!fresh[stage].equals(record[stage])) throw Error(stage+' differs');
  }
}
