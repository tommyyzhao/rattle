# SPDX-License-Identifier: Apache-2.0
"""Assemble the dependency-free offline CLI and its in-process API."""
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

root = Path(__file__).resolve().parent
out = Path(sys.argv[1])
runtime = base64.b64encode((root / '.build/vm.wasm').read_bytes()).decode()
sample = json.dumps((root / 'sample.rt').read_text())
manifest = json.loads((out / 'index.json').read_text())
manifest['parts'] = []
for i in range(5):
    file = out / f'data{i}.mjs'
    manifest['parts'].append({'file': file.name, 'hash': hashlib.sha256(file.read_bytes()).hexdigest()})

# Sources use one-line named imports. Deduplicate Node bindings and keep
# the host and kit implementation private in the assembled ES module.
imports = {}
bodies = []
for source in ['object.mjs', 'trace-reader.mjs', 'loops.mjs', 'scheduler.mjs', 'devices.mjs', 'proof.mjs', 'host.mjs', 'compiler.mjs', 'api.mjs', 'worker.mjs', 'self-test.mjs', 'cli.mjs']:
    for line in (root / source).read_text().splitlines():
        if line.startswith('import '):
            bindings, module = re.fullmatch(r"import \{(.*)\} from '([^']+)';", line).groups()
            if module.startswith('node:'):
                imports.setdefault(module, set()).update(bindings.split(','))
            continue
        if source == 'proof.mjs' and not line.startswith('export async function checkProof'):
            line = line.removeprefix('export ')
        if line == 'export {selfTest};':
            continue
        if source in ('object.mjs', 'trace-reader.mjs', 'loops.mjs', 'scheduler.mjs', 'devices.mjs', 'host.mjs', 'compiler.mjs') and not line.startswith('export class CompileError'):
            line = line.removeprefix('export ')
        bodies.append(line)
prelude = ['// SPDX-License-Identifier: Apache-2.0']
for module, bindings in imports.items():
    prelude.append("import {" + ','.join(sorted(bindings)) + "} from '" + module + "';")
embedded = [
    f'const manifest = {json.dumps(manifest, separators=(",", ":"))};',
    f"const runtime = Buffer.from('{runtime}','base64');",
    f'const sample = {sample};',
]
# In the source tree the generated imports resolve kit parts in the
# chosen output directory. Released modules always resolve them as siblings.
source_url = json.dumps(out.resolve().as_uri() + '/')
(root / '.build/embedded.mjs').write_text(
    '\n'.join('export ' + line for line in embedded)
    + f'\nexport const partURL = file => new URL(file,{source_url});\n')
embedded.append("const partURL = file => new URL(file,import.meta.url);")
(out / 'rattle.mjs').write_text('\n'.join(prelude + embedded + bodies) + '\n')
for name in ('example.mts', 'rattle.d.mts'):
    shutil.copyfile(root / name, out / name)
