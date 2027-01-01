# SPDX-License-Identifier: Apache-2.0
"""Check two complete trace modules without using producer offsets or lengths."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def address(offset):
    # Every context field lies in the four-byte positive signed LEB range.
    value = 0x200000 + offset
    return [65, 128 + value % 128, 128 + (value >> 7) % 128,
            128 + (value >> 14) % 128, value >> 21]


def statements(report):
    rows = report.splitlines()
    if len(rows) != 2:
        raise ValueError('expected two modules')
    pre = []
    post = []
    for r in range(31):
        pre += address(8*r) + [41, 3, 0, 33, r+1]
        post += address(8*r) + [32, r+1, 55, 3, 0]
    pre += address(768) + [53, 2, 0, 33, 32, 66, 128, 128, 160, 2, 33, 37]
    post += address(768) + [32, 32, 62, 2, 0]
    post += address(776) + [32, 37, 55, 3, 0, 32, 0, 11]
    yield 'set_option maxRecDepth 5000'
    yield 'open TraceModule BranchBytes'
    yield f'def entryBytes := ({pre} : Package.Bytes) ++ (guardBytes 4).map Int.toNat'
    yield f'def exitBytes := (lapBytes 4).map Int.toNat ++ {post}'
    for j, (row, w) in enumerate(zip(rows, [0xb5000040, 0x54000041])):
        if not re.fullmatch(r'(?:[0-9a-f]{2}){700,850}', row):
            raise ValueError('invalid observed module')
        yield f'def image{j} : Package.Bytes := {list(bytes.fromhex(row))}'
        call = f'0x480004 0x480008 {w} 1'
        yield f'def cond{j} := (BranchBytes.code {call}).map Int.toNat'
        yield (f'example : BranchBytes.check {call} (cond{j}.map Int.ofNat) = true '
               ':= by decide +kernel')
        # ADD X0,X0,#1 / condition / ADD X1,X1,#1 / B head (no bytes).
        chunks = f'[[32,1,66,1,124,33,1],cond{j},[32,2,66,1,124,33,2],[]]'
        yield (f'example : validate image{j} entryBytes {chunks} exitBytes = true '
               ':= by decide +kernel')
        changed = chunks.replace('124', '125', 1)
        yield (f'example : validate image{j} entryBytes {changed} exitBytes = false '
               ':= by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 4096:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked two complete modules and rejected two changed arithmetic templates')
