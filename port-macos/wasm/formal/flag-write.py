# SPDX-License-Identifier: Apache-2.0
"""Replay complete flag-setting traces against their guest bytes."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(report):
    rows = report.splitlines()
    programs = [
        [0xf1000400, 0x54ffffe1],
        [0xab01001f, 0x54000066, 0xea020002, 0x17fffffd],
        [0xb17fffe0, 0xeb01001f, 0x54ffffc2],
        [0xea00001f, 0x54000060, 0xab010000, 0x54ffffa5],
    ]
    if len(rows) != len(programs):
        raise ValueError('expected four flag-setting traces')
    yield 'set_option maxRecDepth 5000'
    for j, (row, words) in enumerate(zip(rows, programs)):
        if not re.fullmatch(r'(?:[0-9a-f]{2}){750,1100}', row):
            raise ValueError('unexpected module size or encoding')
        image = bytearray.fromhex(row)
        data = b''.join(w.to_bytes(4, 'little') for w in words)
        path = list(range(0, len(data), 4))
        call = f'MixedTrace.check {list(data)} {path}'
        yield f'example : {call} {list(image)} = true := by decide +kernel'
        # Change the first N-bit mask from 8 to 4, keeping the Wasm valid.
        mask = image.index(bytes([32, 35, 66, 60, 136, 66, 8, 131])) + 6
        image[mask] = 4
        yield f'example : {call} {list(image)} = false := by decide +kernel'
        image[mask] = 8
        # Clear the S bit (ADDS/SUBS/ANDS become ADD/SUB/AND).
        altered = bytes([*data[:3], data[3] ^ 32, *data[4:]])
        yield (f'example : MixedTrace.check {list(altered)} {path} {list(image)} = false '
               ':= by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 9000:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'FlagsObserved.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked four flag-setting traces and rejected four changed masks and four cleared S bits')
