# SPDX-License-Identifier: Apache-2.0
"""Create a reproducible offline ZIP with the compiler kit's notices."""
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

root = Path(__file__).resolve().parent
dist, kit, archive = map(Path, sys.argv[1:])
files = {}
for name in ['rattle.mjs', 'rattle.d.mts', 'example.mts', *(f'data{i}.mjs' for i in range(5))]:
    files[name] = dist / name
for name in ['README.md', 'sample.rt', 'floats.rt', 'check.py', 'test-worker.mjs',
             'test-session.mjs', 'test-floats.mjs', 'test-cache.mjs', 'test-collatz.mts']:
    files[name] = root / name
for name in ['LICENSE', 'NOTICE']:
    files[name] = kit / name
for file in (kit / 'notices').rglob('*'):
    if file.is_file():
        files[file.relative_to(kit).as_posix()] = file
if not any(name.startswith('notices/') for name in files):
    sys.exit('missing compiler kit notices')
sums = []
with ZipFile(archive, 'x') as output:
    for name, file in sorted(files.items()):
        data = file.read_bytes()
        sums.append(f'{hashlib.sha256(data).hexdigest()}  {name}\n')
        output.writestr(ZipInfo(name), data)
    output.writestr(ZipInfo('SHA256SUMS'), ''.join(sums))
print(hashlib.sha256(archive.read_bytes()).hexdigest(), archive)
