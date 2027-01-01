# SPDX-License-Identifier: Apache-2.0
"""Check a complete offline compiler + AnTT release against this source tree.

Run python3 verify_release.py path/to/rattle-wasm.zip before distribution.
This checks consistency, not publisher identity or proof of generated code.
"""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile


RUNTIME_FILES = ('object.mjs', 'trace-reader.mjs', 'loops.mjs', 'scheduler.mjs', 'devices.mjs', 'host.mjs', 'compiler.mjs')


def digest(data):
    return sha256(data).hexdigest()


def verify(z):
    members = z.namelist()
    if len(set(members)) != len(members):
        raise ValueError('duplicate archive member')
    required = {'rattle.mjs', 'SHA256SUMS', '.build/vm.wasm', *RUNTIME_FILES,
                'test-proof.mjs', 'test-replay.mjs', 'direct/Model.antt',
                'notices/antt/NOTICE.md', 'LICENSE', 'NOTICE', 'sum.antt'}
    for name, count in [('data', 5), ('antt', 4), ('std', 2)]:
        required.update(f'{name}{i}.mjs' for i in range(count))
    missing = required.difference(members)
    if missing:
        raise ValueError('incomplete release: ' + ', '.join(sorted(missing)))
    hashes = {f: digest(z.read(f)) for f in sorted(members) if f != 'SHA256SUMS'}
    if z.read('SHA256SUMS') != ''.join(f'{h}  {f}\n' for f, h in hashes.items()).encode():
        raise ValueError('archive checksums differ')

    cli = z.read('rattle.mjs').decode()
    line, = (s for s in cli.splitlines() if s.startswith('const manifest = ') and s.endswith(';'))
    manifest = json.loads(line[len('const manifest = '):-1])
    files = [f'data{i}.mjs' for i in range(5)]
    if manifest['parts'] != [dict(file=f, hash=hashes[f]) for f in files]:
        raise ValueError('compiler parts differ from CLI')
    encoded = base64.b64encode(z.read('.build/vm.wasm')).decode()
    if f"const runtime = Buffer.from('{encoded}','base64');" not in cli.splitlines():
        raise ValueError('interpreter differs from CLI')

    for name in RUNTIME_FILES:
        module = Path(__file__).with_name(name).read_bytes()
        if z.read(name) != module:
            raise ValueError(f'{name} differs from source')
        body = '\n'.join(s if s.startswith('export class CompileError') else s.removeprefix('export ')
                         for s in module.decode().splitlines() if not s.startswith('import ')) + '\n'
        if cli.count(body) != 1:
            raise ValueError(f'{name} differs from CLI')

    # Preserve the exact split order even if a base64 word spans two parts.
    source = Path(__file__).with_name('proof.mjs').read_text()
    body = '\n'.join(s if s.startswith('export async function checkProof') else s.removeprefix('export ')
                     for s in source.splitlines() if not s.startswith('import ')) + '\n'
    if cli.count(body) != 1:
        raise ValueError('proof checker differs from CLI')
    pins = re.findall(r"\['(antt|std)',([0-9]+),'([a-f0-9]{64})'\]", source)
    if [(name, count) for name, count, _ in pins] != [('antt', '4'), ('std', '2')]:
        raise ValueError('unexpected proof asset declarations')
    for name, count, expected in pins:
        pieces = []
        for i in range(int(count)):
            part = z.read(f'{name}{i}.mjs')
            if not part.startswith(b'export default "') or not part.endswith(b'";\n'):
                raise ValueError('invalid proof part wrapper')
            pieces.append(part[16:-3])
        if digest(base64.b64decode(b''.join(pieces), validate=True)) != expected:
            raise ValueError('wrong proof data: ' + name)
    return hashes['rattle.mjs']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    with ZipFile(args.archive) as archive:
        print('verified compiler and AnTT parts for CLI', verify(archive))
