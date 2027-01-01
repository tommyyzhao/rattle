# SPDX-License-Identifier: Apache-2.0
"""Check the raw X1, flags and PC bytes used by the memory-loop return predicate."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(raw):
    pc, data, end = 0x480000, 0x500000, 2048 * 65536
    cases = [
        ([0xf9400020], 0, 0, 0, None),
        ([0xf9400020], 0, 1, 1, None),
        ([0xf9400020], data, 2048, 0, None),
        ([0xf9400020], 0, 2, 2, 0),
        ([0xf9400420], 2**32 + data, 2048, 2048, 0),
        ([0xf81ff020], pc, 2, 2, 0),
        ([0xf8408420], end, 2048, 2042, 0),
        ([0xf9400040, 0xf9400020], end-7, 3072, 3071, 1),
        ([0xf9400040, 0xf9400043, 0xf9000020], pc-7, 4096, 4094, 2),
    ]
    report = json.loads(raw)
    if type(report) is not list or len(report) != len(cases):
        raise ValueError('expected nine returns')
    yield """
namespace ObservedReturns
def mem (x tail : List Nat) (p : Nat) :=
  if 0x200300 ≤ p then tail[p-0x200300]?.getD 0
  else if 0x200008 ≤ p then x[p-0x200008]?.getD 0 else 0

def check (rows : TraceExit.Rows) (fuel left : Nat) (x tail : List Nat) :=
  let m := mem x tail
  ContextExit.verify (LoopReturn.view m 2048) 0x480000 (0x480000+4*rows.length)
    rows fuel left (Restart.load m).pc
"""
    for (words, base, grant, expected, retry), row in zip(cases, report):
        if type(row) is not list or len(row) != 3:
            raise ValueError('invalid return')
        left, x, tail = row
        if (type(left) is not int or left != expected or
                type(x) is not str or not re.fullmatch('[0-9a-f]{16}', x) or
                type(tail) is not str or not re.fullmatch('[0-9a-f]{32}', tail)):
            raise ValueError('unexpected balance or malformed byte projection')
        x, tail = bytes.fromhex(x), bytes.fromhex(tail)
        dest = pc + 4*(retry or 0)
        if x != base.to_bytes(8, 'little') or tail != (13).to_bytes(8, 'little') + dest.to_bytes(8, 'little'):
            raise ValueError('unexpected context')
        path = [(pc+4*j, w) for j, w in enumerate(words + [0x18000000-len(words)])]

        def test(balance, register, state, result):
            return (f'example : check {path} {grant} {balance} {list(register)} {list(state)} '
                    f'= {result} := by decide +kernel')

        yield test(left, x, tail, 'true')
        yield test(grant+1, x, tail, 'false')
        yield test(left, x, tail[:-1]+bytes([128]), 'false')
        if retry is not None:
            yield test(left, data.to_bytes(8, 'little'), tail, 'false')
    yield 'end ObservedReturns'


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
    print('checked nine returns and rejected 24 altered balances, PCs and retry bases')
