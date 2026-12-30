# SPDX-License-Identifier: Apache-2.0
"""Check the GNU build ID required for cross-process AnTT artifacts."""
from hashlib import sha256
import struct


def build_id(host):
    # Our rust-lld invocation emits a 20-byte descriptor in a PT_NOTE.
    # The source stamp alone cannot identify a linker build across processes.
    with host.open("rb") as file:
        head = file.read(64)
        if len(head) != 64 or head[:7] != b"\x7fELF\x02\x01\x01" or head[18:20] != b"\xb7\0":
            raise ValueError("expected an ELF64 AArch64 AnTT host")
        offset, = struct.unpack_from("<Q", head, 32)
        size, count = struct.unpack_from("<HH", head, 54)
        if size != 56 or count > 128:
            raise ValueError("invalid AnTT host segments")
        file.seek(offset)
        headers = file.read(size * count)
        if len(headers) != size * count:
            raise ValueError("truncated AnTT host segments")
        for kind, _, start, _, _, length, _, _ in struct.iter_unpack("<II6Q", headers):
            if kind != 4 or length > 65536:
                continue
            file.seek(start)
            notes = file.read(length)
            pos = 0
            while pos + 12 <= len(notes):
                names, desc, tag = struct.unpack_from("<III", notes, pos)
                name = pos + 12
                data = name + ((names + 3) & ~3)
                pos = data + ((desc + 3) & ~3)
                if pos > len(notes):
                    break
                if (tag, names, desc) == (3, 4, 20) and notes[name:data] == b"GNU\0":
                    return notes[data:data + desc].hex()
    raise ValueError("rebuild the AnTT host with --build-id=sha1 before checking contracts")


def compiler_id(host):
    if not host.exists() or host.name == "rattle-compiler.elf":
        raise ValueError("source proofs require an AnTT host or the LLVM proof seed")
    host = host.resolve(strict=True)
    build_id(host)
    # A self-built CLI loads a sibling image. The LLVM seed links the
    # compiler and all shims into a single file. Keep the layouts disjoint.
    guest = host.with_name("rattle-compiler.elf")
    paths = [host]
    if host.name == "llvm-cli":
        if guest.exists() or guest.is_symlink():
            raise ValueError("mixed standalone and hosted compiler layouts")
    else:
        paths.append(guest)
    result = []
    for path in paths:
        digest = sha256()
        with path.open("rb") as file:
            for block in iter(lambda: file.read(1 << 20), b""):
                digest.update(block)
        result.append(digest.hexdigest())
    return tuple(result)
