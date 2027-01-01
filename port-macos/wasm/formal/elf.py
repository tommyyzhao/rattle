# SPDX-License-Identifier: Apache-2.0
"""Compare the linked ELF observations in test-symbols.mjs with the Lean reader."""
import argparse
import base64
from hashlib import sha256
import os
import re
import runpy
from pathlib import Path
import struct
import subprocess
import tempfile

from check import boundary_model


def symbol_offsets(lines, elf):
    native = Path(__file__).resolve().parents[1] / 'linux-arm64'
    if not native.exists():
        native = native.parent.parent / 'linux-arm64'
    symbols = runpy.run_path(str(native / 'native_elf.py'))['symbols']
    digest, = (s for s in lines if s.startswith('wordmath-elf '))
    if digest != 'wordmath-elf '+sha256(elf).hexdigest():
        raise ValueError('ELF does not match report')
    if digest != 'wordmath-elf 708b187ba68185f694080f4f3b676a50fafaf4782520697af450c9b6ffe7afba':
        raise ValueError('unexpected baseline wordmath ELF')
    offsets = []
    names = {b'wordmath::'+n.encode(): n for n in ('difference', 'product', 'larger')}
    found = symbols(elf, names, max_bytes=8192)
    for key, name in names.items():
        row, = (s for s in lines if s.startswith(name+' '))
        pc, count, cases = map(int, row.split()[1:])
        if (pc, count, cases) != (found[key][0], len(found[key][1]), 320):
            raise ValueError('unexpected symbol extent')
        offsets.extend(range(pc, pc+4*count, 4))
    if len(set(offsets)) != len(offsets):
        raise ValueError('overlapping symbols')
    return offsets


def examples(line, memory, offsets, elf):
    _, raw, pair, length = line.split()
    header = bytes.fromhex(raw)
    stub = bytes.fromhex(pair)
    start, table = struct.unpack_from('<QQ', header, 24)
    if not elf.startswith(header) or elf[start+72:start+80] != stub:
        raise ValueError('ELF directory or startup mismatch')
    size, count = struct.unpack_from('<HH', header, 54)
    if table != 64 or size != 56 or not count or len(header) != table + count*size:
        raise ValueError('unexpected program headers')
    rows = []
    top = limit = 0
    for kind, flags, off, addr, _, file_size, memory_size, _ in struct.iter_unpack(
            '<IIQQQQQQ', header[table:]):
        if kind != 1:
            continue
        if off < top or off != addr or file_size > memory_size or addr+memory_size > 2**32-0x400000:
            raise ValueError('unexpected PT_LOAD')
        rows.append([off, addr, file_size, memory_size, flags & 1])
        top, limit = addr + memory_size, off + file_size
    setup, jump = struct.unpack('<II', stub)
    if setup != 0x1000005c or jump >> 26 != 5 or limit != int(length) or limit < len(header):
        raise ValueError('unexpected startup or image length')
    imm = jump & 0x3ffffff
    target = start+76 + 4*(imm if imm < 2**25 else imm-2**26)
    for p, n in [(start+72, 8), (target, 4), (192752, 4)]:
        if p % 4 or not any(x and off <= p and p+n <= off+sz for off, _, sz, _, x in rows):
            raise ValueError('expected executable file range')
    expected = ((0x400000+top+65535)//65536)*65536+(65 << 20)
    if memory != [128 << 20, 0x400000+top, max(128 << 20, expected)]:
        raise ValueError('unexpected Wasm memory growth')
    return f"""
namespace Observation
def raw : List Nat := {list(header)}
def pair : List Nat := {list(stub)}
def fields (s : Segments.Load) : List Nat :=
  [s.off,s.addr,s.filesz,s.memsz,if s.executable then 1 else 0]
example : (Elf.directory raw).map (fun x => (x.1, x.2.map fields)) =
    some ({start},{rows}) := by decide +kernel
example : (Elf.directory raw).map (fun x => (Package.base + Elf.high x.2,
    max Package.capacity (Elf.request x.2))) = some ({memory[1]}, {memory[2]}) := by decide +kernel
set_option maxRecDepth 4096 in
example : (Elf.directory raw).map (fun x => LinkedTrace.permitted x.2 {offsets}) =
    some true := by decide +kernel
example : Elf.little pair 0 4 = 0x1000005c ∧ Elf.little pair 4 4 / 2^26 = 5 ∧
    ({target} : Int) = {start}+76 + Branches.sx (Elf.little pair 4 4) 26 * 4 := by decide +kernel
end Observation
"""


def certificates(elf):
    # Only offsets come from the certificate. Lean checks the list shape,
    # order and every decoded word against the actual Calls declarations.
    model = Path(__file__).with_name('Calls.lean').read_text()
    for name in ('difference', 'product', 'left', 'right'):
        body = model.split(f'def {name} : Path := [', 1)[1].split(']', 1)[0]
        offsets = [int(x) for x in re.findall(r'\((\d+),', body)]
        rows = [(p, list(elf[p:p+4])) for p in offsets]
        if not rows or any(len(data) != 4 for _, data in rows):
            raise ValueError('missing call path bytes')
        yield (f'set_option maxRecDepth 4096 in\n'
               f'example : (Elf.directory Observation.raw).map (fun x => '
               f'LoadedCalls.check x.2 Calls.{name} {rows}) = some true := by decide +kernel\n')


def near_example(line, records, elf):
    _, caller, helper = records.split()
    caller, helper = list(bytes.fromhex(caller)), list(bytes.fromhex(helper))
    _, pc, target, symbol, reference, before, after = line.split()
    pc, target, symbol, reference = map(int, (pc, target, symbol, reference))
    src, dst = ([int(x) for x in words.split(',')] for words in (before, after))
    if (len(src) != 6 or len(dst) != 6 or any(not 0 <= x < 2**32 for x in src+dst)
            or not 0 <= symbol < 2**64 or not 0 <= reference < 2**64
            or pc != 512240 or target != 192672):
        raise ValueError('unexpected call witness')
    if tuple(dst) != struct.unpack_from('<6I', elf, pc):
        raise ValueError('linked call mismatch')
    wrong = caller.copy()
    wrong[-1] ^= 1
    return (f'example : Relocation.accepts {pc} {target} {symbol} {reference} '
            f'{src} {dst} = true := by decide +kernel\n'
            f'set_option maxRecDepth 4096 in\n'
            f'example : ObjectFile.call {caller} {helper} {pc+0x400000} {target+0x400000} {reference} '
            f'{src} {dst} = true := by decide +kernel\n'
            f'set_option maxRecDepth 4096 in\n'
            f'example : ObjectFile.call {wrong} {helper} {pc} {target} {reference} '
            f'{src} {dst} = false := by decide +kernel\n'
            f'set_option maxRecDepth 4096 in\n'
            f'example : ObjectFile.call {caller} {helper} {pc} {target} {reference} '
            f'{src} {dst} = true := by decide +kernel\n')


def mir_examples(definition, line, records, elf):
    # near_example independently compares the linked words with the ELF.
    near_example(line, records, elf)
    _, payload = definition.split()
    row = bytes.fromhex(payload)
    _, caller, helper = records.split()
    _, pc, target, _, reference, before, after = line.split()
    # This emitted function has a short name and a present header.
    if len(row) < 32 or row[8] >= 255:
        raise ValueError('unexpected MIR record')
    header = 9 + row[8]
    if row[header:header+1] != b'\x01' or len(row) < header+5:
        raise ValueError('missing MIR signature')
    source = header + 5 + int.from_bytes(row[header+1:header+5], 'little')
    if row[source:source+5] != struct.pack('<BI', 1, 59) or len(row) < source+64:
        raise ValueError('unexpected MIR packet')
    start = source+5
    ref = int(reference)
    if row[start+38:start+46] != ref.to_bytes(8, 'little'):
        raise ValueError('MIR target differs from relocation')
    args = (f'{list(bytes.fromhex(caller))} {list(bytes.fromhex(helper))} '
            f'{int(pc)+0x400000} {int(target)+0x400000} {ref} '
            f'{list(map(int, before.split(",")))} {list(map(int, after.split(",")))}')
    for index in (None, 0, 9, header, source, source+1, start+38, start+55, start+58):
        changed = bytearray(row)
        if index is not None:
            changed[index] ^= 1
        yield ('set_option maxRecDepth 4096 in\n'
               f'example : BodySymbol.productCall {list(changed)} {args} = '
               f'{str(index is None).lower()} := by decide +kernel\n')


def helper_examples(lines):
    sub, = (s for s in lines if s.startswith('subtract-helper '))
    _, sub_id, sub_hex = sub.split()
    records, = (s for s in lines if s.startswith('records '))
    _, _, mul_hex = records.split()
    near, = (s for s in lines if s.startswith('near '))
    for op, identity, encoded in [('sub', int(sub_id), sub_hex), ('mul', int(near.split()[4]), mul_hex)]:
        record = bytes.fromhex(encoded)
        if not 0 <= identity < 2**64 or len(record) != 226:
            raise ValueError('unexpected helper record')
        # The baseline record ends with 116 code bytes and one eight-byte fixup list.
        start = len(record)-124
        for at in (None, 1, 10, start, start+28, start+72, start+80, start+108, len(record)-1):
            changed = bytearray(record)
            if at is not None:
                changed[at] ^= 1
            expect = f'some (Helper.pathFor .{op})' if at is None else 'none'
            yield ('set_option maxRecDepth 4096 in\n'
                   f'example : Helper.inspect .{op} {list(changed)} {identity} = {expect} := by decide +kernel\n')


def file_examples(full, definition, line, records):
    _, payload = full.split()
    data = base64.b64decode(payload, validate=True)
    if len(data) > 8192:
        raise ValueError('oversized body file')
    header = data.split(b'\n', 1)[0].split(b' ')
    if len(header) != 3 or not header[1] or len(header[1]) > 128:
        raise ValueError('invalid compiler identifier')
    _, caller, helper = records.split()
    _, pc, target, _, reference, before, after = line.split()
    args = (f'{list(bytes.fromhex(helper))} {int(pc)+0x400000} {int(target)+0x400000} '
            f'{int(reference)} {list(map(int, before.split(",")))} {list(map(int, after.split(",")))}')
    chunks = ',\n'.join(str(list(data[i:i+64])) for i in range(0, len(data), 64))
    yield f"""
namespace BodyObservation
set_option maxRecDepth 24576
set_option maxHeartbeats 3000000
def file : List Nat := [{chunks}].flatten
def compiler : List Nat := {list(header[1])}
def caller : List Nat := {list(bytes.fromhex(caller))}
def expected : List Nat := {list(bytes.fromhex(definition.split()[1]))}
def selectRow (xs : List Nat) := (BodyFile.resolve compiler xs caller).map BodyFile.encode
example : selectRow file = some expected := by decide +kernel
example : BodyFile.check compiler file caller {args} = true := by decide +kernel

-- Synthetic framing tests. Checksums are intentionally opaque to the model.
def envelope (own linked : List (List Nat)) :=
  BodyFile.banner compiler ++ VersionBlock.little 8 10 ++ List.replicate 22 0 ++
  [own.length] ++ own.flatten ++ [0,0,0,linked.length] ++ linked.flatten ++ List.replicate 32 0
def decoy := List.replicate 8 0 ++ [1,65,1] ++ VersionBlock.little 4 expected.length ++ expected ++ [0]
example : selectRow (envelope [decoy,expected] []) = some expected := by decide +kernel
example : selectRow (envelope [decoy] []) = none := by decide +kernel
example : selectRow (envelope [] [expected]) = none := by decide +kernel
example : selectRow (envelope [expected,expected] []) = none := by decide +kernel
example : selectRow (envelope [expected,expected.set 0 0] []) = none := by decide +kernel
example : selectRow (envelope [expected,expected.set 9 65] []) = none := by decide +kernel
example : selectRow (envelope [expected] [] ++ [0]) = none := by decide +kernel
end BodyObservation
"""


def object_example(lines, data):
    if len(data) > 32768:
        raise ValueError('oversized wordmath object')
    if [s for s in lines if s.startswith('wordmath-object ')] != ['wordmath-object '+sha256(data).hexdigest()]:
        raise ValueError('object does not match report')
    chunks = ',\n'.join(str(list(data[i:i+64])) for i in range(0, len(data), 64))
    return f"""
namespace BodyObservation
set_option maxRecDepth 65536
set_option maxHeartbeats 3000000
def obj : List Nat := [{chunks}].flatten
example : ObjectIndex.select compiler obj ObjectIndex.label = some caller := by decide +kernel
end BodyObservation
"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--object', type=Path)
    parser.add_argument('--elf', required=True, type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 16384:
        raise ValueError('oversized report')
    if args.elf.stat().st_size > 1024*1024:
        raise ValueError('oversized ELF')
    elf = args.elf.read_bytes()
    lines = args.report.read_text().splitlines()
    line, = (s for s in lines if s.startswith('elf64 '))
    memory, = (s for s in lines if s.startswith('memory '))
    near, = (s for s in lines if s.startswith('near '))
    records, = (s for s in lines if s.startswith('records '))
    full, = (s for s in lines if s.startswith('bodies '))
    definition, = (s for s in lines if s.startswith('definition '))
    extra = ''
    if args.object:
        if args.object.stat().st_size > 32768:
            raise ValueError('oversized wordmath object')
        extra = object_example(lines, args.object.read_bytes())
    elif any(s.startswith('wordmath-object ') for s in lines):
        raise ValueError('object required by report')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Linked.lean'
        offsets = symbol_offsets(lines, elf)
        observed = examples(line, [int(x) for x in memory.split()[1:]], offsets, elf)
        path.write_text(boundary_model()+'\n'+observed+near_example(near, records, elf)
                        +''.join(mir_examples(definition, near, records, elf))
                        +''.join(file_examples(full, definition, near, records))
                        +''.join(helper_examples(lines))
                        +''.join(certificates(elf)))
        output = ['--root='+folder, '-o', path.with_suffix('.olean')] if extra else []
        subprocess.run([args.lean, '-j1', '-s65536', '-DwarningAsError=true', *output, path],
                       check=True, timeout=90)
        if extra:
            # Use a separate Lean process to bound the peak memory of kernel reduction.
            path = Path(folder) / 'Application.lean'
            path.write_text('import Linked\n'+extra)
            subprocess.run([args.lean, '-j1', '-s131072', '-DwarningAsError=true', path],
                           env=dict(os.environ, LEAN_PATH=folder), check=True, timeout=150)
            print('checked application object, block checksums and selected function bytes')
    print('checked linked ELF64 directory, signed startup displacement and product call, executable symbol ranges and four call paths, checked MIR identity and rejected eight altered records, resolved full bodies file and tested seven layouts, checked two helpers and rejected 16 changed records')
