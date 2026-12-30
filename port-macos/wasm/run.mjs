// SPDX-License-Identifier: Apache-2.0
import {readFileSync} from 'node:fs';
import {basename} from 'node:path';
import {execute} from './host.mjs';

const [file,...args] = process.argv.slice(2);
if (!file) throw Error('usage: node run.mjs APP.wasm [args...]');
const app = new WebAssembly.Module(readFileSync(file));
process.exitCode = execute(app,null,[basename(file,'.wasm'),...args]);
