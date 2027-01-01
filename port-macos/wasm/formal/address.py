# SPDX-License-Identifier: Apache-2.0
"""Check the complete immediate accesses emitted by V8's host against the Lean specification."""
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


def split(row):
    if (type(row) is not list or len(row) != 4 or
            any(type(x) is not int for x in row[:3]) or type(row[3]) is not str or
            not re.fullmatch(r'(?:[0-9a-f]{2}){1,128}', row[3])):
        raise ValueError('invalid access bytes')
    a, b, c, raw = row
    code = list(bytes.fromhex(raw))
    if not 1 < a < b < c < len(code):
        raise ValueError('invalid fragment boundaries')
    return a, b, c, code


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 131072)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    rows, guest, sequence = json.loads(data)
    expected = list(cases())
    if type(rows) is not list or len(rows) != len(expected):
        raise ValueError('expected 364 complete access fragments')
    for word, row in zip(expected, rows):
        a, b, c, code = split(row)
        offset = c + (4 if (word >> 22) & 3 == 0 else 2)
        if not 1 < a < b < c < offset < len(code) or code[offset] != 0:
            raise ValueError('invalid access boundaries or memarg')

        def example(data, expected):
            parts = f'⟨{data[:a]},{data[a:b]},{data[b:c]},{data[c:]}⟩'
            return (f'example : Transfer.check {word} 0x480000 0x480008 0x480000 0 '
                    f'{data} {parts} = {expected} := by decide +kernel')

        yield example(code, 'true')
        changed = code.copy()
        changed[1] = 2 if changed[1] == 1 else 1
        yield example(changed, 'false')
        shifted = code.copy()
        shifted[offset] = 1
        yield example(shifted, 'false')


    words = [0xf8008420, 0x389ff022, 0x79000422, 0x79400423, 0xf90000c3, 0xf94000c5, 0x17fffffa]
    image = b''.join(w.to_bytes(4, 'little') for w in words)
    if guest != image.hex() or type(sequence) is not list or len(sequence) != 6:
        raise ValueError('unexpected dependent access trace')
    fragments = []
    for row in sequence:
        a, b, c, code = split(row)
        fragments.append(f'⟨{code},⟨{code[:a]},{code[a:b]},{code[b:c]},{code[c:]}⟩⟩')
    yield 'namespace ObservedTransfers'
    yield 'def fs : List Transfer.Fragment := [' + ','.join(fragments) + ']'
    yield 'def mem (xs : List Nat) (p : Nat) := xs[p-0x480000]?.getD 0'
    for wrong in (False, True):
        data = list(image)
        if wrong:
            data[20] ^= 1
        yield ('example : Transfer.accepted 0x480000 0x48001c '
               f'(mem {data}) 0x480000 0 fs = {str(not wrong).lower()} := by decide +kernel')
    yield 'end ObservedTransfers'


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
    print('checked 364 complete accesses and rejected 364 changed bases and 364 shifted offsets, checked dependent trace and changed final word')
