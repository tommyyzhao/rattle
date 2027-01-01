# SPDX-License-Identifier: Apache-2.0
"""Check the memory guards emitted by V8's host against the Lean specification."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zlib

from check import boundary_model


def cases():
    base = 0x480000
    for j in (0, 1, 63, 64, 127, 128, 510):
        for size in range(4):
            for kind in range(4):
                if kind >= 2 and kind+size > 4:
                    continue
                yield (str(kind == 0).lower(), 1 << size, base,
                       base+4*(j+2), base+4*j, j)


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 32768)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    rows = json.loads(data)
    expected = list(cases())
    if type(rows) is not list or len(rows) != len(expected):
        raise ValueError('expected 91 emitted memory guards')
    for fields, row in zip(expected, rows):
        if type(row) is not str or not re.fullmatch(r'(?:[0-9a-f]{2}){35,80}', row):
            raise ValueError('invalid guard bytes')
        code = list(bytes.fromhex(row))
        if code[7] != 84:
            raise ValueError('expected unsigned comparison')
        call = 'MemoryGuard.check ' + ' '.join(map(str, fields))
        yield f'example : {call} {code} = true := by decide +kernel'
        code[7] = 83
        yield f'example : {call} {code} = false := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 8192:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'GuardsObserved.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_bytes()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 91 memory guards and rejected 91 signed comparisons')
