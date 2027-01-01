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
  return function build(root, sources, {check = false} = {}) {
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
    step('object','--baseline','--checks',name,'--lossy-casts',name,
      '--interface','core.rti','--codegen-interface','core.rtc',
      '--interface','std.rti','--codegen-interface','std.rtc',
      '--output','app.object','/src/'+root);
    let wasm;
    if (!check) {
      step('link','--unproved','--output','program',...objects,'app.object');
      wasm = packageProgram(runtime,files.get('/program'));
    }
    return {wasm,timings,stderr:Buffer.concat(messages).toString()};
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
