# SPDX-License-Identifier: Apache-2.0
"""Check emitted register bodies against independently reconstructed A64 words."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statement(k, body, accepted):
    bases = [0x9ac00800, 0x9ac00c00, 0x8b000000, 0xcb000000, 0x8a000000,
             0xaa000000, 0xca000000, 0x9b000000, 0x9b008000]
    words = []
    for j, base in enumerate(bases):
        d, n, m = (k+j) % 32, (3*k+j) % 32, (5*k+1+j) % 32
        acc = (7*k+j) % 32 if j >= 7 else 0
        words.append(base | m << 16 | acc << 10 | n << 5 | d)
    return (f'example : RegisterStack.check {words} {list(body)} = {accepted} '
            ':= by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 16384:
        raise ValueError('oversized report')
    rows = json.loads(args.report.read_text())
    if type(rows) is not list or len(rows) != 32:
        raise ValueError('expected 32 emitted bodies')
    lines = [boundary_model()]
    for k, text in enumerate(rows):
        if type(text) is not str or not re.fullmatch(r'(?:[0-9a-f]{2}){1,150}', text):
            raise ValueError('invalid register bytes')
        body = bytes.fromhex(text)
        lines.append(statement(k, body, 'true'))
        if k == 0:
            if body[12:13] != b'\x80':
                raise ValueError('missing div_u')
            lines.append(statement(k, body[:12] + b'\x7f' + body[13:], 'false'))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text('\n'.join(lines) + '\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 32 emitted register bodies (288 words) and rejected a signedness mutation')
