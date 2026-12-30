// SPDX-License-Identifier: Apache-2.0
// Mirror linux-arm64/compile-native.sh, with both steps inside Wasm.
import {readFileSync as read} from 'node:fs';
import {basename,dirname,relative} from 'node:path';
import {execute,packageProgram} from './host.mjs';

export function compile(runtime,resource,source,modules) {
  const vm = new WebAssembly.Module(runtime);
  const front = resource('front');
  const library = 'core,os,access,heap,global,alloc,std';
  const objects = library.split(',').map(s=>s+'.object');
  const headers = ['core.rti','core.rtc','std.rti','std.rtc'];
  const files = new Map([...objects,...headers].map(s=>['/'+s,resource(s)]));
  const name = basename(source,'.rt').replace(/[^a-zA-Z0-9_]/g,'_');
  for (const file of [source,...modules]) {
    const path = relative(dirname(source),file);
    if (path.startsWith('../') || !path.endsWith('.rt')) throw Error('expected .rt below source directory');
    files.set('/src/'+path,read(file));
  }
  function step(command,...rest) {
    const code = execute(vm,front,['front',command,'--target','aarch64-linux',
      '--library-crates',library,'--crate-name',name,...rest],files);
    if (code) process.exit(code);
  }
  step('object','--baseline','--checks',name,'--lossy-casts',name,
    '--interface','core.rti','--codegen-interface','core.rtc',
    '--interface','std.rti','--codegen-interface','std.rtc',
    '--output','app.object','/src/'+basename(source));
  step('link','--unproved','--output','program',...objects,'app.object');
  const image = files.get('/program');
  const wasm = packageProgram(runtime,image);
  return wasm;
}
