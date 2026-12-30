# SPDX-License-Identifier: Apache-2.0
"""Recognize the direct-entry compiler ABI before executing a trusted build."""
from hashlib import sha256
import struct

from native_elf import symbols

# Pin the compiler/host ABI independently of the supplied table and trailer.
TABLE = "7f0d980a02969ff1641a5049d6054f76f6b868474d2a37431e46e7c37c17ce46"
# entry.S with stage_cli's envp scan. The proof host enters at word 18.
START = (0xF94003F0, 0x8B306FF0, 0x91004210, 0xF840861B, 0xB5FFFFFB,
         0xA8C10600, 0xB40000E0, 0xF100181F, 0x54FFFFA1, 0xF140043F,
         0x540000E0, 0xF140103F, 0x540000A0, 0xD2800FC0, 0xD2800BC8,
         0xD4000001, 0xD4200000, 0x910003E4, 0x1000005C, 0x140000E5)
GUARD = (0xB50000BB, 0xD2800FA0, 0xD2800BC8, 0xD4000001, 0xD4200000)


def imports(elf, table):
    if sha256(table).hexdigest() != TABLE or not elf.endswith(table):
        raise ValueError("wrong shim table")
    wanted = {name: i for i, name in enumerate(table.splitlines())}
    found = symbols(elf, wanted, prefix=b"rattle_shim_antt_")
    if {i for name, i in wanted.items() if name not in found} != {129, 130, 131, 132, 136}:
        raise ValueError("unexpected set of reachable AnTT shims")
    if len({pc for pc, _ in found.values()}) != len(found):
        raise ValueError("duplicate shim address")
    return wanted, found


def check_entry(elf):
    entry, = struct.unpack_from("<Q", elf, 24)
    if struct.unpack_from("<20I", elf, entry) != START:
        raise ValueError("expected standalone compiler startup")


def validate(elf, table):
    wanted, found = imports(elf, table)
    check_entry(elf)
    for name, (_, code) in found.items():
        if code != (*GUARD, 0xF9400370 | wanted[name] << 10, 0xD61F0200):
            raise ValueError(f"invalid guarded table transfer for {name!r}")
