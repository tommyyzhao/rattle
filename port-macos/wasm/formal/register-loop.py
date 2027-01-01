# SPDX-License-Identifier: Apache-2.0
"""Bind complete Wasm trace images to little-endian guest programs."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(report):
    rows = report.splitlines()
    programs = [
        (0, [0x9ac10810, 0x9b018202, 0xaa1003e0, 0x17fffffd]),
        (20, [0x8b010002, 0xcb010042, 0x8a000042, 0xca010042, 0x9b010042,
              0x9ac10c42, 0x8b00001f, 0x17fffff9]),
        (0, [0x14000000]),
    ]
    if len(rows) != len(programs):
        raise ValueError('expected three complete register modules')
    yield 'set_option maxRecDepth 5000'
    for j, (row, (off, words)) in enumerate(zip(rows, programs)):
        if not re.fullmatch(r'(?:[0-9a-f]{2}){700,850}', row):
            raise ValueError('unexpected module size or encoding')
        yield f'def observed{j} : Package.Bytes := {list(bytes.fromhex(row))}'
        data = bytearray(off) + b''.join(w.to_bytes(4, 'little') for w in words)
        call = f'{off} {len(words)-1} observed{j}'
        yield f'example : RegisterLoop.fromFile {list(data)} {call} = true := by decide +kernel'
        # Change one operand or the self-branch, then check the original image.
        data[off] ^= 1
        yield f'example : RegisterLoop.fromFile {list(data)} {call} = false := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 6000:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked three complete register modules and rejected three changed guest files')
