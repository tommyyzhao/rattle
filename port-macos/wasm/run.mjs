// SPDX-License-Identifier: Apache-2.0
import {readFileSync} from 'node:fs';
import {basename} from 'node:path';
import {execute,programModule} from './host.mjs';

const [file,...args] = process.argv.slice(2);
if (!file) throw Error('usage: node run.mjs APP.wasm [args...]');
const runtime = readFileSync(new URL('.build/vm.wasm',import.meta.url));
const app = programModule(runtime,readFileSync(file));
process.exitCode = execute(app,null,[basename(file,'.wasm'),...args]);
