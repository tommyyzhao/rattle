# SPDX-License-Identifier: Apache-2.0
"""Check the target of a standalone Rattle sample before comparing it on Linux."""
import struct
import sys


def check_elf(path):
    with open(path, "rb") as file:
        header = file.read(64)
    if len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError(f"{path}: expected little-endian ELF64")
    kind, machine, version, entry = struct.unpack_from("<HHIQ", header, 16)
    if kind not in (2, 3) or machine != 62 or version != 1 or not entry:
        raise ValueError(f"{path}: expected x86-64 ELF executable with an entry point")


if __name__ == "__main__":
    try:
        check_elf(sys.argv[1])
    except (OSError, ValueError) as error:
        sys.exit(str(error))
