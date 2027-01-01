# SPDX-License-Identifier: Apache-2.0
"""Check the branch slices emitted by V8's host against the Lean specification."""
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
    ops = [0x54000000+c for c in range(16)]
    ops.extend((op << 24) | r for op in (0x34, 0x35, 0xb4, 0xb5) for r in range(32))
    for w in ops:
        yield 'check', base+4, base+8, w | 64, '1'
        yield 'check', base+4, base, w | 0xffffe0, '1'
    for j in (62, 63, 126, 127, 254, 255, 510, 511):
        yield 'check', base+4*j, base, 0x54000001 | ((-j % 524288) << 5), str(j)
    for offset in (0, 4):
        for opcode in (0x14000000, 0x94000000):
            yield 'direct', base+offset, base, opcode | (0x3ffffff if offset else 0), ''


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 32768)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    rows = json.loads(data)
    expected = list(cases())
    if type(rows) is not list or len(rows) != len(expected):
        raise ValueError('expected 300 emitted branches')
    for (kind, pc, target, w, index), row in zip(expected, rows):
        if type(row) is not str or not re.fullmatch(r'(?:[0-9a-f]{2}){0,80}', row):
            raise ValueError('invalid fragment bytes')
        code = list(bytes.fromhex(row))
        call = f'BranchBytes.{kind} {pc} {target} {w} {index}'
        yield f'example : {call} {code} = true := by decide +kernel'
        # Invert the predicate, or switch between B and BL, keeping the
        # observed byte slice fixed. Both source instructions remain legal.
        bit = 31 if kind == 'direct' else 0 if w >> 24 == 0x54 else 24
        changed = f'BranchBytes.{kind} {pc} {target} {w ^ (1 << bit)} {index}'
        # AL and NV share exactly the same predicate.
        if w >> 24 == 0x54 and w % 16 >= 14:
            changed = f'BranchBytes.check {pc} {target} {w ^ 2} {index}'
        yield f'example : {changed} {code} = false := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 8192:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'BranchesObserved.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_bytes()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 300 emitted branch fragments and rejected 300 changed instructions')
