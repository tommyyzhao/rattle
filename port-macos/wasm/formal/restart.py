# SPDX-License-Identifier: Apache-2.0
"""Check the suspended syscall ABI against bytes recorded by restart.mjs."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from check import boundary_model


def statements(rows):
    if len(rows) != 4:
        raise ValueError('expected three pending syscalls and guard table')
    tables = json.loads(rows[-1])
    if not isinstance(tables, list) or len(tables) != 3:
        raise ValueError('expected three allow lists')
    for table, bound, predicate in zip(tables, (512, 512, 1024), (
            'fun n => PrefixGuard.allows n 0 0', 'fun n => PrefixGuard.allows n 3 0',
            'fun c => PrefixGuard.allows 257 3 c')):
        if not isinstance(table, list) or not all(type(n) is int and 0 <= n < bound for n in table):
            raise ValueError('invalid allow list')
        if table != sorted(set(table)):
            raise ValueError('noncanonical allow list')
        for start in range(0, bound, 32):
            inputs = list(range(start, start+32))
            results = [n for n in table if n in inputs]
            yield f'example : {inputs}.filter ({predicate}) = {results} := by decide +kernel'
    for op, row in zip((257, 262, 332), rows):
        data = json.loads(row)
        budget = 32 if op == 257 else 27
        fields = [op, 0, 4195104, 72417280 if op == 262 else 0, 32, 72417280,
                  0, 72417280, 4194680, 0, 4194704, budget-16]
        raw = data.pop('context')
        if not re.fullmatch('[0-9a-f]{1584}', raw) or data != dict(
                op=op, index=16, budget=budget, fields=fields, instruction=0xd63f0380,
                fd=4, next=72421376):
            raise ValueError('unexpected restart capture')
        # No generated identifiers or Lean expressions come from the log.
        buf = bytes.fromhex(raw)
        yield f'def observed{op} (p : Nat) : Nat :='
        yield '  match (p-0x200000)/8 with'
        for i in range(99):
            slot = list(buf[8*i:8*i+8])
            if any(slot):
                yield f'  | {i} => ({slot}[p%8]?).getD 0'
        yield '  | _ => 0'
        yield f'def saved{op} := Restart.load observed{op}'
        yield (f'example : Restart.request saved{op} ⟨[],72421376,4⟩ = '
               f'⟨{fields[:7]},4,72421376⟩ := by decide +kernel')
        yield (f'example : [saved{op}.x 12,saved{op}.x 30,saved{op}.x 31,'
               f'saved{op}.pc,saved{op}.fuel] = {fields[7:]} := by decide +kernel')
        yield (f'example : (Restart.advance (Restart.enter saved{op} {budget}) 0).fuel'
               f' = {budget-17} := by decide +kernel')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 8192:
        raise ValueError('oversized restart report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Observed.lean'
        path.write_text(boundary_model()+'\n'+'\n'.join(statements(args.report.read_text().splitlines()))+'\n')
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked three pending syscall contexts and budgets plus 2048 host policy decisions')
