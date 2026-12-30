#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the selected template checks on a real executable and corrupted copies."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import struct
import sys
import tempfile
from native_elf import CHECKED_SUM, verify, words


def check(image, directory):
    verify(image)
    data = bytearray(image.read_bytes())
    phoff, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    headers = [phoff + i * size for i in range(count)]
    header, = [h for h in headers if struct.unpack_from("<II", data, h) == (1, 5)]
    start, = struct.unpack_from("<Q", data, header + 8)
    length, = struct.unpack_from("<Q", data, header + 32)
    end = start + length
    jump = data.index(words(0x98000071, 0x8B110210, 0xD61F0200), start, end) - 4
    call = data.index(words(0x100000D0, 0xF81F8C90), start, end) + 8
    add = next(data.index(words(0xAB110000 + 33*d), start, end) for d in range(16)
               if data.find(words(0xAB110000 + 33*d), start, end) >= 0)
    mutations = [("machine", 18), ("entry", 24), ("execute", header+4),
                      ("jump", jump), ("call", call), ("distance", jump+16),
                      ("read flags", add+4), ("flip carry", add+8), ("write flags", add+12)]
    checked = data.find(CHECKED_SUM, start, end)
    if checked >= 0:
        mutations.extend([("branch condition", checked+8), ("store result", checked+12)])
    for name, pos in mutations:
        data[pos] ^= 1
        path = directory / name
        path.write_bytes(data)
        data[pos] ^= 1
        try:
            with redirect_stdout(StringIO()):
                verify(path)
        except ValueError:
            pass
        else:
            raise AssertionError(f"missed corruption in {name}")
        path.unlink()
    print(f"{len(mutations)} ELF mutation controls rejected")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]), Path(tmp))
