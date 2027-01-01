# SPDX-License-Identifier: Apache-2.0
"""Check the JSON output of vector.mjs with the Lean kernel."""
import argparse
import itertools
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CASES = [(0, -14), (3, -9), (3, 0), (3, 1), (3, 2), (3, 3)]


def example(live, a, b, row):
    result, data = row
    if type(result) is not int or not -14 <= result <= 8 or type(data) is not list or len(data) > 8:
        raise ValueError('invalid observation')
    if any(type(v) is not int or not 1 <= v <= 10 for v in data):
        raise ValueError('invalid byte')
    segments = []
    for start, (size, count) in zip((1, 5, 9), (a, b, (2, 2))):
        segments.append(f'⟨{list(range(start, start+size))},{count}⟩')
    xs = '[' + ','.join(segments) + ']'
    return (f'example : run {live} 0 {xs} = {result} ∧ delivered {live} {xs} = {data} '
            ':= by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    rows = json.loads(args.report.read_text())
    tests = list(itertools.product(('false', 'true'), CASES, CASES))
    if type(rows) is not list or len(rows) != len(tests):
        raise ValueError('incomplete observations')
    lines = ['import Std', (HERE / 'VectorIO.lean').read_text(), 'open VectorIO']
    lines.extend(example(*test, row) for test, row in zip(tests, rows))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text('\n'.join(lines) + '\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=60)
    print(f'checked {len(rows)} host counts and byte sequences')
