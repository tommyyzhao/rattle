#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check freestanding ELF structure and selected A64 templates in the linked bytes."""
from hashlib import sha256
from pathlib import Path
import struct
import sys


def require(test, what):
    if not test:
        raise ValueError(what)


def sites(code, needle):
    start = 0
    while True:
        at = code.find(needle, start)
        if at < 0:
            return
        if at % 4 == 0:
            yield at
        start = at + 1


def words(*values):
    return struct.pack(f"<{len(values)}I", *values)


# The optimized i64 Sum::sum_one consumes only V. The branch skips the
# store and return on signed overflow. Match the whole fast path, never
# accept an arbitrary ADDS followed by a conditional branch.
CHECKED_SUM = words(0xF94000F1, 0xAB1100C6, 0x540000A6, 0xF90000E6,
                    0xD2800020, 0xF840849E, 0xD65F03C0)


def inspect_code(code, reference=False):
    # Use the exact suffix, including the unreachable original indirect
    # branch. A displacement or an embedded literal alone is not a site.
    jumps = calls = additions = 0
    for call, suffix in ((False, words(0x98000071, 0x8B110210, 0xD61F0200)),
                         (True, words(0xF81F8C90, 0xD61F0220))):
        for pos in sites(code, suffix):
            branch = pos - 4
            if call:
                if pos < 12 or code[pos-12:pos-8] != words(0x100000D0):
                    continue
                original = code[pos-8:pos] == words(0x98000091, 0x8B110211)
            else:
                original = code[branch:pos] == words(0x100000B0)
            require(branch >= 0 and pos + len(suffix) + 4 <= len(code), "partial branch")
            distance, = struct.unpack_from("<i", code, pos + len(suffix))
            target = pos + len(suffix) + 4 + distance
            delta = target - branch
            require(target % 4 == 0 and 0 <= target < len(code), "invalid code target")
            if reference or not -(1 << 27) <= delta < (1 << 27):
                require(original, f"incorrect indirect transfer at {branch:#x}")
            else:
                if call:
                    require(code[pos-8:pos-4] == words(0xF81F8C90), f"missing return push at {pos-8:#x}")
                expected = 0x14000000 | ((delta // 4) & 0x3FFFFFF)
                require(code[branch:pos] == words(expected), f"incorrect B at {branch:#x}")
            if call:
                calls += 1
            else:
                jumps += 1
    fixup = words(0xD53B4210, 0xD2630210, 0xD51B4210)
    for d in range(16):
        for pos in sites(code, words(0xAB110000 + 33*d)):
            if not reference and pos >= 4 and code.startswith(CHECKED_SUM, pos - 4):
                continue
            require(code[pos+4:pos+16] == fixup, f"incorrect carry fixup at {pos:#x}")
            additions += 1
    return jumps, calls, additions


def layout(elf):
    text, length, start, stop = layout_with_rela(elf)
    return text, length, (stop - start) // 24


def layout_with_rela(elf):
    """Return the checked text extent and half-open RELA byte range."""
    require(elf[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", elf, 16) == (3, 183),
            "expected an AArch64 little-endian ELF64 PIE")
    entry, phoff = struct.unpack_from("<QQ", elf, 24)
    size, count = struct.unpack_from("<HH", elf, 54)
    require(size == 56 and phoff + count * size <= len(elf), "invalid program header table")
    segments = [struct.unpack_from("<IIQQQQQQ", elf, phoff + i * size) for i in range(count)]
    require(not any(s[0] == 3 for s in segments), "unexpected interpreter")
    require([s[1] for s in segments if s[0] == 0x6474E551] == [6], "expected RW stack")
    loads = [s for s in segments if s[0] == 1]
    require([s[1] for s in loads] == [4, 5, 6], "expected R, RX and RW")
    end = 0
    for _, _, offset, addr, _, filesz, memsz, align in loads:
        require(offset == addr and offset % 16384 == 0 and align >= 16384
                and align & (align-1) == 0 and addr >= end and filesz <= memsz
                and offset + filesz <= len(elf), "invalid PT_LOAD layout")
        end = addr + memsz
    text, length = loads[1][2], loads[1][5]
    require(text <= entry < text + length and entry % 4 == 0, "invalid entry point")
    dynamic, = [s for s in segments if s[0] == 2]
    table = dict(struct.iter_unpack("<QQ", elf[dynamic[2]:dynamic[2]+dynamic[5]]))
    require(1 not in table and table[9] == 24 and table[8] % 24 == 0 and
            table[7] + table[8] <= loads[0][5], "unexpected dynamic dependencies or RELA")
    for offset in range(table[7], table[7] + table[8], 24):
        place, kind, _ = struct.unpack_from("<QQq", elf, offset)
        require(kind == 1027 and loads[2][3] <= place <= end-8, "invalid AArch64 relocation")
    return text, length, table[7], table[7] + table[8]


def symbol_entries(elf):
    """Share the section and name validation for code and data symbols."""
    shoff, = struct.unpack_from("<Q", elf, 40)
    stride, count = struct.unpack_from("<HH", elf, 58)
    if stride != 64 or shoff + count * stride > len(elf):
        raise ValueError("invalid section table")
    sections = [struct.unpack_from("<IIQQQQIIQQ", elf, shoff+i*stride) for i in range(count)]
    sym, = [s for s in sections if s[1] == 2]
    strings = sections[sym[6]]
    if sym[9] != 24 or strings[1] != 3 or any(s[4]+s[5] > len(elf) for s in (sym, strings)):
        raise ValueError("invalid symbol or string table")
    names = elf[strings[4]:strings[4]+strings[5]]

    def entries():
        for off, info, _, section, pc, length in struct.iter_unpack("<IBBHQQ", elf[sym[4]:sym[4]+sym[5]]):
            yield names[off:names.index(b"\0", off)], info, section, pc, length

    return sections, entries()


def symbols(elf, wanted, *, prefix=None, max_bytes=256):
    # Parse the exact same immutable bytes for both metadata and instructions.
    start, size, _ = layout(elf)
    sections, entries = symbol_entries(elf)
    found = {}
    for name, info, section, pc, length in entries:
        if name not in wanted:
            if prefix is not None and name.startswith(prefix):
                raise ValueError(f"unexpected symbol: {name!r}")
            continue
        code = sections[section]
        if (name in found or info != 0x12 or code[1] != 1 or code[2] & 6 != 6
                or code[3] != code[4] or not (start <= pc and pc + length <= start + size)
                or not (code[3] <= pc and pc + length <= code[3]+code[5])
                or not 0 < length <= max_bytes or length % 4 or pc % 4):
            raise ValueError(f"invalid or unsupported function: {name!r}")
        found[name] = (pc, struct.unpack_from(f"<{length//4}I", elf, pc))
    if prefix is None and found.keys() != wanted.keys():
        raise ValueError(f"missing symbols: {wanted.keys()-found.keys()}")
    return found


def overflow_address(elf):
    """Identify the Linux ARM64 reporter, including its two inline messages."""
    pc, body = symbols(elf, {b"_overflow": None}, max_bytes=512)[b"_overflow"]
    # Relocation-free .text from overflow.S. Check independently of the
    # compiler so an inherited x86 reporter fails even if its B resolves.
    if sha256(words(*body)).hexdigest() != "cfd5ce456e7a590fb0807feb601edd0f0cc7467d776ec4ec56b321c600138f3a":
        raise ValueError("unexpected ARM64 overflow handler")
    return pc


def verify(path, reference=False):
    elf = path.read_bytes()
    text, length, relocations = layout(elf)
    counts = inspect_code(elf[text:text + length], reference)
    require(all(counts), f"missing template coverage {counts}")
    print(f"{path.name}: {len(elf)} bytes, {relocations} relocations, "
          f"{counts[0]} jumps, {counts[1]} calls, {counts[2]} additions", flush=True)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        verify(Path(arg))
