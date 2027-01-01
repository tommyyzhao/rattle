# SPDX-License-Identifier: Apache-2.0
"""Replay guest-observed cold startup bytes against the Lean model."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(rows):
    vectors = [('main',), ('tool', '', 'abc', ''), ('λ', '猫', 'a b', '🦀')]
    cases = [(extent, args) for extent in (512, 67108865) for args in vectors]
    if len(rows) != len(cases):
        raise ValueError('expected six startup frames')
    for row, (extent, args) in zip(rows, cases):
        size, raw = row.split()
        if int(size) != extent or not re.fullmatch(r'(?:[0-9a-f]{2}){65,256}', raw):
            raise ValueError('unexpected startup capture')
        actual = list(bytes.fromhex(raw))
        argv = [list(x.encode('utf-8')) for x in args]
        model = f'Arguments.frame (Elf.stack [⟨0,0,512,{extent},true⟩]) {argv}'
        yield f'example : {model} = {actual} := by decide +kernel'
        # Change argc, the first pointer, argv and env terminators, page
        # size, then the final terminator. Keep frame length unchanged.
        for pos in (0, 8, 8*(len(args)+1), 8*(len(args)+2), 8*(len(args)+4), -1):
            wrong = actual.copy()
            wrong[pos] ^= 1
            yield f'example : {model} ≠ {wrong} := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 4096:
        raise ValueError('oversized startup report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'StartupObserved.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text().splitlines()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked six guest startup frames and rejected 36 changed bytes')
