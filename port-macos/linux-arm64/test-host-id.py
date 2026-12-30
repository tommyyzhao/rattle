#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the linker note and two-part compiler checks without a core build."""
from pathlib import Path
import struct
import tempfile
from host_id import build_id, compiler_id


def elf(note, kind=4):
    head = bytearray(64)
    head[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<H", head, 18, 183)
    struct.pack_into("<Q", head, 32, len(head))
    struct.pack_into("<HH", head, 54, 56, 1)
    ph = struct.pack("<II6Q", kind, 4, 120, 0, 0, len(note), len(note), 4)
    return head + ph + note


def test(folder):
    host = folder / "rattle-host"
    image = folder / "rattle-compiler.elf"
    note = struct.pack("<III", 4, 20, 3) + b"GNU\0" + bytes(range(20))
    other = struct.pack("<III", 2, 1, 1) + b"A\0\0\0B\0\0\0"
    for bad in (elf(b""), elf(note, 1), elf(note[:-1]), elf(note.replace(b"GNU", b"ELF")),
                elf(note)[0:90], elf(note.replace(b"\x03\0\0\0", b"\x04\0\0\0"))):
        host.write_bytes(bad)
        try:
            build_id(host)
        except ValueError:
            continue
        raise AssertionError("accepted an invalid linker note")
    host.write_bytes(elf(other + note))
    if build_id(host) != bytes(range(20)).hex():
        raise AssertionError("missed GNU note after another record")
    image.write_bytes(b"guest1")
    original = compiler_id(host)
    image.write_bytes(b"guest2")
    if compiler_id(host) == original:
        raise AssertionError("ignored a changed guest")
    image.write_bytes(b"guest1")
    host.write_bytes(elf(other + note) + b"changed with the same build ID")
    if compiler_id(host) == original:
        raise AssertionError("ignored a changed host")
    print("validated aligned linker note, rejected six malformed inputs and two compiler changes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp))
