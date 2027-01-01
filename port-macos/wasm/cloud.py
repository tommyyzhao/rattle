# SPDX-License-Identifier: Apache-2.0
"""Pack the offline CLI, proofs and test sources for one ten-file upload."""
from hashlib import sha256
import json
from pathlib import Path
import sys

dist, out = map(Path, sys.argv[1:])
root = Path(__file__).resolve().parent
out.mkdir(parents=True)
sources = ['test-runtime.mjs', 'test-proof.mjs', 'test-replay.mjs', 'benchmark.mjs', 'bench.rt',
           'threads.rt', 'mutex.rt', 'io.rt', 'sum.antt']
names = [f'{name}{i}.mjs' for name, count in [('data', 5), ('antt', 4), ('std', 2)]
         for i in range(count)]
parts = [(dist / name).read_bytes() for name in names]
payload = b''.join(parts)
if b'*/' in payload:
    raise ValueError('unexpected closing comment in encoded data')
manifest = [[name, len(part), sha256(part).hexdigest()] for name, part in zip(names, parts)]
files = {name: (root / name).read_text() for name in sources}
files['rattle.mjs'] = (dist / 'rattle.mjs').read_text()
script = '''// SPDX-License-Identifier: Apache-2.0
// Run node cloud0.mjs alongside cloud1.mjs ... cloud9.mjs. Unpacks only.
import {createHash} from 'node:crypto';
import {readFileSync,mkdirSync,writeFileSync} from 'node:fs';
const manifest = ''' + json.dumps(manifest) + ''';
const files = ''' + json.dumps(files) + ''';
const prefix = Buffer.from('/*RATTLE-DATA\\n');
const pieces = Array.from({length:10},(_,i)=>{
  const file = readFileSync(new URL('cloud'+i+'.mjs',import.meta.url));
  const at = file.lastIndexOf(prefix);
  if (at<0 || file.subarray(-3).toString()!=='*/\\n') throw Error('bad part '+i);
  return file.subarray(at+prefix.length,-3);
});
const bytes=Buffer.concat(pieces);
let p=0;
for (const [name,size,hash] of manifest) {
  const part = bytes.subarray(p,p+size);
  if (createHash('sha256').update(part).digest('hex')!==hash) throw Error('digest mismatch '+name);
  files[name]=part;
  p+=size;
}
if (p!==bytes.length) throw Error('trailing bytes');
mkdirSync('rattle-check');
for(const [name,data] of Object.entries(files)) writeFileSync('rattle-check/'+name,data,{flag:'wx'});
console.log('Extracted',Object.keys(files).length,'files in rattle-check');
'''
for i in range(10):
    content = script.encode() if i == 0 else b''
    content += b'/*RATTLE-DATA\n' + payload[i * len(payload) // 10:(i + 1) * len(payload) // 10] + b'*/\n'
    if len(content) >= 4_500_000:
        raise ValueError('data part too large')
    (out / f'cloud{i}.mjs').write_bytes(content)
