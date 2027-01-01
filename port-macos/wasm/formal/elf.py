# SPDX-License-Identifier: Apache-2.0
"""Compare the linked ELF observations in test-symbols.mjs with the Lean reader."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

from check import boundary_model


def examples(line, memory):
    _, raw, pair, length = line.split()
    header = bytes.fromhex(raw)
    stub = bytes.fromhex(pair)
    start, table = struct.unpack_from('<QQ', header, 24)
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
example : Elf.little pair 0 4 = 0x1000005c ∧ Elf.little pair 4 4 / 2^26 = 5 ∧
    ({target} : Int) = {start}+76 + Branches.sx (Elf.little pair 4 4) 26 * 4 := by decide +kernel
end Observation
"""


def near_example(line, records):
    _, caller, helper = records.split()
    caller, helper = list(bytes.fromhex(caller)), list(bytes.fromhex(helper))
    _, pc, target, symbol, reference, before, after = line.split()
    pc, target, symbol, reference = map(int, (pc, target, symbol, reference))
    src, dst = ([int(x) for x in words.split(',')] for words in (before, after))
    if (len(src) != 6 or len(dst) != 6 or any(not 0 <= x < 2**32 for x in src+dst)
            or not 0 <= symbol < 2**64 or not 0 <= reference < 2**64
            or pc != 512240 or target != 192672):
        raise ValueError('unexpected call witness')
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--lean', default='lean')
    args = parser.parse_args()
    if args.report.stat().st_size > 16384:
        raise ValueError('oversized report')
    lines = args.report.read_text().splitlines()
    line, = (s for s in lines if s.startswith('elf64 '))
    memory, = (s for s in lines if s.startswith('memory '))
    near, = (s for s in lines if s.startswith('near '))
    records, = (s for s in lines if s.startswith('records '))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'Linked.lean'
        path.write_text(boundary_model()+'\n'+examples(line, [int(x) for x in memory.split()[1:]])
                        +near_example(near, records))
        subprocess.run([args.lean, '-j1', '-DwarningAsError=true', path], check=True, timeout=90)
    print('checked linked ELF64 directory, signed startup displacement and product call')
