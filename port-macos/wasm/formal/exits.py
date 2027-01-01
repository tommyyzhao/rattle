# SPDX-License-Identifier: Apache-2.0
"""Check the observed grant, remainder and PC using the Lean trace model."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check import boundary_model


def examples(report):
    cases = [[0x91000400, 0x17ffffff], [0xd61f0000, 0x17ffffff],
             [0xd503201f, 0xf9400020, 0x17fffffe], [0xb5000040, 0x17ffffff],
             [0xd503201f, 0xb5ffffc0, 0x17fffffe], [0xf1000400, 0x54ffffe1],
             [0xf1000400, 0x54ffffe1], [0x35000000]]
    if type(report) is not list or len(report) != len(cases):
        raise ValueError('expected eight trace reports')
    for i, (expected, (words, rows)) in enumerate(zip(cases, report)):
        if words != expected or type(rows) is not list or len(rows) != 6:
            raise ValueError('unexpected trace')
        path = [(0x480000+4*j, word) for j, word in enumerate(expected)]
        yield f'def recorded{i} := TraceExit.path {path}'
        n = len(path)
        grants = [0, n-1, n, n+1, 1024*n-1, 1024*n]
        for grant, row in zip(grants, rows):
            if type(row) is not list or len(row) != 3 or row[0] != grant or not all(
                    type(v) is int and 0 <= v < 2**32 for v in row):
                raise ValueError('unexpected handoff')
            _, left, pc = row
            call = f'TraceExit.check recorded{i} {grant} {left}'
            yield f'example : {call} {pc} = true := by decide +kernel'
            yield f'example : {call} {pc ^ 1} = false := by decide +kernel'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 8192:
        raise ValueError('oversized report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(examples(json.loads(args.report.read_text())))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 48 trace returns and rejected 48 changed PCs')
