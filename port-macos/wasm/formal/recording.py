# SPDX-License-Identifier: Apache-2.0
"""Check real mode-5 returns against a straight path with one terminal transfer."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check import boundary_model


def statements(rows):
    yield """
namespace Samples
open Recording
def sample (n kind fuel : Nat) : List Nat :=
  let step := fun pc : Nat =>
    if pc + 4 = 0x480000 + 4*n then
      if kind = 0 then (0x480000,false)
      else if kind = 1 then (pc+4,true)
      else (0x3ffffc,false)
    else (pc+4,false)
  let r := record ⟨id,step⟩ 0x480000 fuel 0 0x480000
  [r.event,r.tape.length,r.left,r.state]
set_option maxRecDepth 8192
"""
    cases = [(n, kind) for n in (1, 2, 31, 128, 511, 512, 513) for kind in ('loop', 'call', 'low')]
    if len(rows) != len(cases):
        raise ValueError('expected 21 recording observations')
    for row, (n, kind) in zip(rows, cases):
        data = json.loads(row)
        if (not isinstance(data, list) or len(data) != 7 or data[:3] != [n, 2*n+3, kind]
                or not all(type(x) is int and 0 <= x < 2**32 for x in data[3:])):
            raise ValueError('unexpected recording')
        mode = ('loop', 'call', 'low').index(kind)
        yield f'example : sample {n} {mode} {2*n+3} = {data[3:]} := by decide +kernel'
    yield 'end Samples'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 4096:
        raise ValueError('oversized recording report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text().splitlines()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked 21 recorder returns across closure, scheduling calls and low addresses')
