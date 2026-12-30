#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate the Rattle entry method from a relocation-free A64 ELF object."""
from pathlib import Path
import struct
import sys


def words(obj):
    if obj[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", obj, 16) != (1, 183):
        raise ValueError("expected AArch64 ELF64 little-endian relocatable object")
    offset, = struct.unpack_from("<Q", obj, 40)
    size, count, names = struct.unpack_from("<HHH", obj, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", obj, offset + i * size) for i in range(count)]
    strings = sections[names][4]
    index, = [i for i, s in enumerate(sections)
              if obj[strings + s[0]:].startswith(b".text\x00")]
    if any(s[1] in (4, 9) and s[7] == index and s[5] for s in sections):
        raise ValueError("entry code must have no relocations")
    start, length = sections[index][4:6]
    return struct.unpack(f"<{length // 4}I", obj[start:start + length])


def method(code):
    lines = ["    // Generated from entry.S by entry.py.", "    pub fn linux_entry(&mut self) {"]
    for word in code:
        lines.append(f"        self.bytes.extend_from_slice(&0x{word:08X}u32.to_le_bytes());")
    return "\n".join(lines + ["    }", ""])


if __name__ == "__main__":
    print(method(words(Path(sys.argv[1]).read_bytes())), end="")
