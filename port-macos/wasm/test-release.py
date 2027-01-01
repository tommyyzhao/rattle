# SPDX-License-Identifier: Apache-2.0
"""Run with the full offline archive as the sole argument."""
import sys
from zipfile import ZipFile

from verify_release import verify, digest


class Changed:
    """Recompute the outer checksums so the inner checks have to catch the change."""
    def __init__(self, archive, name, data):
        self.archive, self.name, self.data = archive, name, data

    def namelist(self):
        return [n for n in self.archive.namelist() if n != self.name or self.data is not None]

    def read(self, name):
        if name == 'SHA256SUMS':
            return ''.join(f'{digest(self.read(f))}  {f}\n' for f in sorted(self.namelist())
                           if f != 'SHA256SUMS').encode()
        return self.data if name == self.name else self.archive.read(name)


with ZipFile(sys.argv[1]) as archive:
    print('verified', verify(archive))
    for name, value, reason in [
        ('antt0.mjs', None, 'incomplete release'),
        ('std1.mjs', None, 'incomplete release'),
        ('data0.mjs', b'changed', 'compiler parts differ'),
        ('.build/vm.wasm', b'changed', 'interpreter differs'),
        ('compiler.mjs', b'changed', 'compiler.mjs differs from source'),
        ('rattle.mjs', archive.read('rattle.mjs').replace(b'readBodies(bodies).header',
                                                         b"stageHeader(bodies,'bodies')"),
         'compiler.mjs differs from CLI'),
        ('host.mjs', b'changed', 'host.mjs differs'),
        ('scheduler.mjs', b'changed', 'scheduler.mjs differs from source'),
        ('rattle.mjs', archive.read('rattle.mjs').replace(b'path.includes(head,1)', b'false'),
         'scheduler.mjs differs from CLI'),
        ('loops.mjs', b'changed', 'loops.mjs differs from source'),
        ('trace-reader.mjs', None, 'incomplete release'),
        ('rattle.mjs', archive.read('rattle.mjs').replace(b'function proofAsset(', b'function altered('),
         'proof checker differs'),
        ('antt0.mjs', archive.read('antt1.mjs'), 'wrong proof data'),
        ('std1.mjs', b'changed', 'invalid proof part wrapper'),
    ]:
        try:
            verify(Changed(archive, name, value))
        except ValueError as error:
            if not str(error).startswith(reason):
                raise
            print('rejected', name, reason)
        else:
            raise AssertionError(name)
