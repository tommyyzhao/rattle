# SPDX-License-Identifier: Apache-2.0
"""Replay entire mixed trace images against guest files and observed paths."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(report):
    rows = report.splitlines()
    programs = [
        ([0xcb010000, 0xb4000060, 0x8b030042, 0x17fffffd], [0, 4, 8, 12], 7),
        ([0xcb010000, 0x35000040, 0x8b030042, 0xca020042, 0x54ffff81], [0, 4, 12, 16], 7),
        ([0xb4000020, 0xcb010000, 0xb5ffffc0], [0, 4, 8], 11),
        ([0x14000002, 0xd503201f, 0x54000060, 0x8b01001f, 0x17fffffc], [0, 8, 12, 16], 8),
    ]
    if len(rows) != len(programs):
        raise ValueError('expected four mixed trace modules')
    yield 'set_option maxRecDepth 5000'
    for j, (row, (words, path, flip)) in enumerate(zip(rows, programs)):
        if not re.fullmatch(r'(?:[0-9a-f]{2}){700,850}', row):
            raise ValueError('unexpected module size or encoding')
        yield f'def observed{j} : Package.Bytes := {list(bytes.fromhex(row))}'
        data = bytearray(b''.join(w.to_bytes(4, 'little') for w in words))
        call = f'{path} observed{j}'
        yield f'example : MixedTrace.check {list(data)} {call} = true := by decide +kernel'
        # Invert an active condition. A coincident-edge predicate is intentionally skipped.
        data[flip] ^= 1
        yield f'example : MixedTrace.check {list(data)} {call} = false := by decide +kernel'
        data[flip] ^= 1
        yield (f'example : MixedTrace.check {list(data)} {path[:-1]} observed{j} = false '
               ':= by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 7000:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Mixed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked four complete mixed traces and rejected four inverted conditions and four shortened paths')
