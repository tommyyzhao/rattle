# SPDX-License-Identifier: Apache-2.0
"""Check complete V8 loop images including the guarded memory operations."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zlib

from check import boundary_model


def statements(raw):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(base64.b64decode(raw.strip(), validate=True), 16384)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid compressed report')
    modules = json.loads(data)
    programs = [
        [0xf8008420, 0x389ff022, 0x79000422, 0x79400423, 0xf90000c3, 0xf94000c5, 0x17fffffa],
        [0xf9400020, 0xf9000040, 0x17fffffe],
        [0xf8008420, 0x17ffffff],
    ]
    if len(modules) != len(programs):
        raise ValueError('expected three memory loops')
    yield 'namespace ObservedMemoryLoops'
    yield 'set_option maxRecDepth 8192'
    yield 'def mem (xs : List Nat) (p : Nat) := xs[p-0x480000]?.getD 0'
    yield """
def observe (guest : List Nat) (pages : BitVec 32) (count x1 target fuel : Nat) : List Nat :=
  let pc := 0x480000
  let data := fun p => if p < pc then 0x77 else (guest[p-pc]?).getD 0x55
  let bank : Address.Bank := fun i =>
    if i = 0 then 0x83fedcba76543210 else
    if i = 1 then BitVec.ofNat 64 x1 else
    if i = 2 ∨ i = 6 then BitVec.ofNat 64 target else 0
  let result := MemoryLoop.cold pages pc (pc+4*(count+1)) count (fuel/(count+1)) fuel (bank,data)
  [result.left,result.dest] ++ ((List.range 7).map fun i => (result.state.1 i).toNat) ++
    [Transfer.read result.state.2 0x450001 8,Transfer.read result.state.2 0x4b0001 8]
"""
    for i, ((image, cuts, observations), words) in enumerate(zip(modules, programs)):
        if not re.fullmatch(r'(?:[0-9a-f]{2}){700,2048}', image) or len(cuts)+1 != len(words):
            raise ValueError('invalid trace size')
        guest = list(b''.join(w.to_bytes(4, 'little') for w in words))
        original = list(bytes.fromhex(image))
        if len(observations) != 2:
            raise ValueError('expected normal and retry returns')
        n = len(words)
        for retry, values in enumerate(observations):
            if (len(values) != 11 or any(type(v) is not str or not re.fullmatch('[0-9]{1,20}', v)
                                        or int(v) >= 2**64 for v in values)):
                raise ValueError('bad return observations')
            x1 = 0x480000-15 if retry and i == 2 else 0x450001
            target = 0x480000+4*n-1 if retry and i != 2 else 0x4b0001
            grant = 2*n if retry else 3*n-1
            model = f'observe {guest} {2048+i} {n-1} {x1} {target} {grant}'
            actual = list(map(int, values))
            yield f'example : {model} = {actual} := by decide +kernel'
            actual[0] ^= 1
            yield f'example : {model} ≠ {actual} := by decide +kernel'
        mutations = []
        previous = None
        for j, (start, a, b, c, end) in enumerate(cuts):
            if (any(type(x) is not int for x in (start, a, b, c, end)) or
                    not 0 <= start < end <= len(original) or not 1 < a < b < c < end-start or
                    (previous is not None and start != previous)):
                raise ValueError('bad memory fragment')
            previous = end
            offset = start+c+(4 if (words[j] >> 22) & 3 == 0 else 2)
            if offset >= end or original[offset] != 0:
                raise ValueError('bad offset')
            mutations.extend([start+1, offset])
        for k, at in enumerate([None, *mutations]):
            data = original.copy()
            if at is not None:
                data[at] ^= 1
            fragments = []
            for start, a, b, c, end in cuts:
                code = data[start:end]
                parts = f'⟨{code[:a]},{code[a:b]},{code[b:c]},{code[c:]}⟩'
                fragments.append(f'⟨{code},{parts}⟩')
            name = f'loop{i}case{k}'
            yield f'def {name} : List Transfer.Fragment := [' + ','.join(fragments) + ']'
            yield f'def {name}Image : Package.Bytes := {data}'
            call = f'{name} {name}Image'
            yield (f'example : MemoryLoop.check 0x480000 (mem {guest}) {call} = '
                   f'{str(at is None).lower()} := by decide +kernel')
            if at is None:
                guest[-4] ^= 1
                yield f'example : MemoryLoop.check 0x480000 (mem {guest}) {call} = false := by decide +kernel'
                guest[-4] ^= 1
    yield 'end ObservedMemoryLoops'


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
    print('checked three complete memory loops and six returns, rejected 18 altered Wasm images and three guest backedges')
