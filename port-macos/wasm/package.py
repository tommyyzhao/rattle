# SPDX-License-Identifier: Apache-2.0
"""Put the CLI, guest runtime and example in one Node ES module."""
import base64
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
out = Path(sys.argv[1])
runtime = base64.b64encode((root / '.build/vm.wasm').read_bytes()).decode()
sample = json.dumps((root / 'sample.rt').read_text())
index = (out / 'index.json').read_text()
host = (root / 'host.mjs').read_text()
compiler = (root / 'compiler.mjs').read_text().replace("import {execute,packageProgram} from './host.mjs';", "")
cli = f"""
import {{writeFileSync}} from 'node:fs';
import {{brotliDecompressSync}} from 'node:zlib';
const [mode, file, ...args] = process.argv.slice(2);
if (mode === 'example') {{
  process.stdout.write({sample});
}} else if (mode === 'run' && file) {{
  const module = new WebAssembly.Module(read(file));
  process.exitCode = execute(module,null,[basename(file,'.wasm'),...args]);
}} else if (mode === 'compile' && file?.endsWith('.rt') && args[0]?.endsWith('.wasm')) {{
  const parts = await Promise.all([0,1,2,3,4].map(async i => (await import('./data'+i+'.mjs')).default));
  const kit = brotliDecompressSync(Buffer.from(parts.join(''),'base64'));
  const ranges = {index};
  const runtime = Buffer.from('{runtime}','base64');
  const [out,...modules] = args;
  const wasm = compile(runtime,name=>kit.subarray(...ranges[name]),file,modules);
  writeFileSync(out,wasm);
  console.error('compiled',file,'to',out,wasm.length,'bytes');
}} else {{
  throw Error('usage: node rattle.mjs example | compile SOURCE.rt OUTPUT.wasm [MODULE.rt...] | run APP.wasm [args...]');
}}
"""
(out / 'rattle.mjs').write_text(host + compiler + cli)
