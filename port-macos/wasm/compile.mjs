// SPDX-License-Identifier: Apache-2.0
import {readFileSync as read, writeFileSync as write} from 'node:fs';
import {join} from 'node:path';
import {compile,CompileError} from './compiler.mjs';

const [kit,source,out,...modules] = process.argv.slice(2);
if (!kit || !source?.endsWith('.rt') || !out?.endsWith('.wasm'))
  throw Error('usage: node compile.mjs KIT SOURCE.rt OUTPUT.wasm [MODULE.rt...]');
const runtime = read(new URL('./.build/vm.wasm',import.meta.url));
try {
  const wasm = compile(runtime,s=>read(join(kit,s)),source,modules);
  write(out,wasm);
  console.error('compiled',source,'to',out,wasm.length,'bytes');
} catch (error) {
  if (!(error instanceof CompileError)) throw error;
  process.stderr.write(error.stderr);
  process.exitCode = error.code;
}
