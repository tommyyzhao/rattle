# SPDX-License-Identifier: Apache-2.0
"""Replay observed wrapper calls for a post-index load and direct backedge."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check import boundary_model


def statements(raw):
    report = json.loads(raw)
    cases = [(laps, fuel) for laps in (1023, 1024, 1025, 2047, 2048, 2049)
             for fuel in (2047, 2048, 2049, 4096, 4097, 6145)]
    if type(report) is not list or len(report) != len(cases):
        raise ValueError('expected 36 histories')
    yield """
namespace ObservedChunks
def rows : TraceExit.Rows := [(0x480000,0xf8408420),(0x480004,0x17ffffff)]
def replay (final : Nat) : Nat → Nat → List (Nat × Nat × Nat) → Bool
  | _,_,[] => false
  | fuel,laps,(grant,left,base)::tail =>
    let done := min laps (grant/2)
    let rest := fuel-2*done
    let ctx : ContextExit.Context := ⟨fun i => if i = 1 then BitVec.ofNat 64 base else 0,
      ⟨0, by decide⟩,2048⟩
    grant == min fuel 2048 && left == grant-2*done &&
    base == 2048*65536-8*(laps-done) &&
    ContextExit.verify ctx 0x480000 0x480008 rows grant left 0x480000 &&
    if fuel ≤ 2048 ∨ left ≠ 0 then tail.isEmpty && final == rest
    else replay final rest (laps-done) tail
"""
    for expected, row in zip(cases, report):
        if type(row) is not list or len(row) != 4:
            raise ValueError('invalid history')
        laps, fuel, left, calls = row
        if (not all(type(n) is int and 0 <= n <= 6145 for n in row[:3]) or
                (laps, fuel) != expected or type(calls) is not list or not 1 <= len(calls) <= 3 or
                not all(type(c) is list and len(c) == 3 and
                        all(type(n) is int and 0 <= n <= 2**32 for n in c) for c in calls)):
            raise ValueError('unexpected grant sequence')
        trace = list(map(tuple, calls))

        def test(balance, history, result):
            return (f'example : replay {balance} {fuel} {laps} {history} = {result} '
                    ':= by decide +kernel')

        yield test(left, trace, 'true')
        yield test(left+1, trace, 'false')
        grant, rem, base = trace[-1]
        yield test(left, trace[:-1]+[(grant, rem, base-8)], 'false')
        yield test(left, trace+[(0, 0, base)], 'false')
    yield 'end ObservedChunks'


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
    print('checked 36 invocation histories and rejected 108 altered balances, bases and extra calls')
