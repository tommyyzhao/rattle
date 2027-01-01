# SPDX-License-Identifier: Apache-2.0
"""Check the memory address slices emitted by V8's host against the Lean specification."""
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
    for size in range(4):
        for kind in range(4):
            if kind >= 2 and size+kind > 4:
                continue
            for mode in range(5):
                imms = (0, 1, 2048, 4095) if mode == 4 else (-256, -65, -1, 0, 64, 255)
                for k, imm in enumerate(imms):
                    n = (0, 1, 30, 29 if mode in (1, 3) else 31, 15, 7)[k]
                    field = (57 << 24 | imm << 10 if mode == 4 else
                             56 << 24 | (imm % 512) << 12 | mode << 10)
                    yield size << 30 | kind << 22 | field | n << 5 | (n if k % 2 else 31)


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 131072)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    rows = json.loads(data)
    expected = list(cases())
    if type(rows) is not list or len(rows) != len(expected):
        raise ValueError('expected 364 address slices')
    for word, row in zip(expected, rows):
        if (type(row) is not list or len(row) != 3 or
                any(type(x) is not str or not re.fullmatch(r'(?:[0-9a-f]{2}){3,80}', x) for x in row)):
            raise ValueError('invalid address bytes')
        pre, guard, post = (list(bytes.fromhex(x)) for x in row)
        call = f'Address.check {word} 0x480000 0x480008 0x480000 0'
        yield f'example : {call} {pre} {guard} {post} = true := by decide +kernel'
        pre[1] = 2 if pre[1] == 1 else 1
        yield f'example : {call} {pre} {guard} {post} = false := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 8192:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'AddressObserved.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_bytes()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 364 address slices and rejected 364 changed bases')
