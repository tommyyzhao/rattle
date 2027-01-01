# SPDX-License-Identifier: Apache-2.0
"""Check the observed register entry and spill instructions."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import tempfile
import zlib

from check import boundary_model


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 16384)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    entry, spill = json.loads(data)
    for block in (entry, spill):
        if type(block) is not list or len(block) > 512 or not all(
                type(b) is int and 0 <= b <= 255 for b in block):
            raise ValueError('invalid instruction block')
    source = bytes(spill).index(bytes([32, 1, 55, 3, 0])) + 1
    yield 'set_option maxRecDepth 4096'
    for expr, block, index in [('RegisterLoop.entry 0x480000 63', entry, 9),
                               ('RegisterLoop.finish 63', spill, source)]:
        if block[index] != 1:
            raise ValueError('missing X0 operand')
        yield f'example : {expr} = {block} := by decide +kernel'
        block[index] = 2
        yield f'example : {expr} ≠ {block} := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 4096:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_bytes()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked register entry and spill and rejected two changed local operands')
