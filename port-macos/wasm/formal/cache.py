# SPDX-License-Identifier: Apache-2.0
"""Replay the grants and context checks over real V8 trace replies."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check import boundary_model


def statements(rows):
    yield """
namespace ObservedCache
open TraceCache
def rows : TraceExit.Rows :=
  [(0x480000,0x91000400),(0x480004,0x1400000f),
   (0x480040,0xd1000421),(0x480044,0xb5fffde1)]
abbrev Reply := Nat × Nat × Nat × Nat
def state (index pc x : Nat) : State :=
  ⟨fun _ => index,pc,⟨fun r => if r = 1 then BitVec.ofNat 64 x else 0,0,128⟩⟩
def replay (fuel count : Nat) (replies : List Reply) : Option (Nat × Nat × Nat) :=
  let invoke : Invoke := fun s grant =>
    let i := s.mem 0
    let (loan,left,pc,x) := replies[i]?.getD (4097,4097,0,0)
    (if loan = grant then left else 4097,state (i+1) pc x)
  (chunks rows 0x480000 0x480048 invoke (state 0 0x480000 count) fuel).map
    fun (left,t) => (left,t.pc,t.mem 0)
set_option maxRecDepth 4096
"""
    cases = [(n, g) for n in (1024, 2049)
             for g in (0, 3, 4, 4095, 4096, 4097, 8192, 8195, 16391, 2**64-1)]
    if len(rows) != len(cases):
        raise ValueError('expected twenty trace histories')
    for row, (n, grant) in zip(rows, cases):
        count, fuel, replies, left, pc = json.loads(row)
        if (count != n or fuel != str(grant) or not isinstance(replies, list)
                or not 1 <= len(replies) <= 3 or not all(isinstance(r, list) and len(r) == 4
                    and all(type(x) is int and 0 <= x < 2**32 for x in r) for r in replies)
                or type(pc) is not int or not 0 <= pc < 2**32
                or not isinstance(left, str) or left != str(int(left)) or not 0 <= int(left) <= grant):
            raise ValueError('invalid cache report')
        for bad in (0, 1, 2):
            trace = [tuple(r) for r in replies]
            if bad:
                # All possible successors on this path are four-byte aligned.
                loan, rem, addr, x = trace[-1]
                trace[-1] = loan+(bad == 2), rem, addr+(bad == 1), x
            expected = 'none' if bad else f'some ({left},{pc},{len(trace)})'
            yield f'example : replay {grant} {n} {trace} = {expected} := by decide +kernel'
    yield 'end ObservedCache'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 4096:
        raise ValueError('oversized cache report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text().splitlines()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 20 trace histories and rejected 20 changed return PCs and 20 changed grants')
