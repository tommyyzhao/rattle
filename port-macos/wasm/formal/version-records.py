# SPDX-License-Identifier: Apache-2.0
"""Reduce actual version block comparisons with the Lean kernel."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check import boundary_model


def block(record):
    data = bytes.fromhex(record['hex'])
    if not 2 <= len(data) <= 4096:
        raise ValueError('expected a short version block')
    return list(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    if not report['bodies']['id'] or report['bodies']['id'] != report['object']['id']:
        raise ValueError('compiler IDs differ')
    body, obj = block(report['bodies']), block(report['object'])
    source = boundary_model() + """
namespace VersionBlock

def agrees (b o : List Nat) : Bool :=
  match parse b, parse o with
  | some (a,u), some (c,v) =>
      decide (a.length = 4 ∧ c.length = 2 ∧ a.take 2 = c ∧ u = v)
  | _, _ => false

"""
    source += f'def observedBody : List Nat := {body}\n'
    source += f'def observedObject : List Nat := {obj}\n'
    source += """
example : agrees observedBody observedObject = true := by decide +kernel
example : agrees (observedBody ++ [0]) observedObject = false := by decide +kernel
example : agrees observedObject observedBody = false := by decide +kernel
end VersionBlock
"""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(source)
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print(f'checked {len(body)} body bytes and {len(obj)} object bytes, plus two controls')
