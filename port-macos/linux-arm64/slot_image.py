#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Transactional slot-based ARM64 dispatch image patcher.

Adapted from Blood's `compiler/dev_arm64/incremental.blood` and `veneer.blood`:
each function occupies a fixed-capacity slot referenced through an 8-byte
entry table (`ldr x16, [x27, #8*slot]; br x16`, matching `verify-shims.py`).
Same-or-smaller edits patch in place without dirtying the trailing suffix;
growing edits allocate at the tail arena and flip a single 8-byte entry.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import struct
import tempfile


@dataclass
class Symbol:
    slot: int
    body: int
    capacity: int
    length: int


@dataclass
class Stats:
    patched_in_place: int = 0
    relocated: int = 0
    bytes_written: int = 0
    suffix_untouched: int = 0


class SlotImage:
    MAGIC = b"RTLSLOT1"

    def __init__(self, *, max_slots=64, code_reserve=4096):
        if not 1 <= max_slots <= 4096 or code_reserve < 16 or code_reserve % 16 != 0:
            raise ValueError("invalid slot image geometry")
        self.max_slots = max_slots
        self.table_off = 16
        self.code_off = self.table_off + 8 * max_slots
        self.code_end = self.code_off + code_reserve
        self.buf = bytearray(self.code_end)
        self.buf[:8] = self.MAGIC
        struct.pack_into("<II", self.buf, 8, max_slots, code_reserve)
        self.tail = self.code_off
        self.symbols = {}
        self.version = sha256(self.buf).hexdigest()

    @staticmethod
    def align(n, step=16):
        return (n + step - 1) & ~(step - 1)

    @staticmethod
    def dispatch_stub(slot):
        """Return A64 `ldr x16, [x27, #8*slot]; br x16` matching verify-shims.py."""
        if not 0 <= slot < 4096:
            raise ValueError(f"slot out of LDR unsigned-offset range: {slot}")
        ldr = 0xF9400370 | (slot << 10)
        br = 0xD61F0200
        return struct.pack("<II", ldr, br)

    @staticmethod
    def encode_branch(pc, target, *, link=False):
        """Encode A64 B/BL with strict u64 bounds, 4-byte alignment and +/-128 MiB range."""
        if not (0 <= pc < (1 << 64) and 0 <= target < (1 << 64)):
            raise ValueError("branch addresses must fit in u64")
        if pc % 4 != 0 or target % 4 != 0:
            raise ValueError("branch addresses must be 4-byte aligned")
        delta = target - pc
        if delta < -(1 << 27) or delta > (1 << 27) - 4:
            raise ValueError(f"branch offset out of signed 26-bit range: {delta}")
        imm26 = (delta >> 2) & 0x03FF_FFFF
        opcode = 0x9400_0000 if link else 0x1400_0000
        return struct.pack("<I", opcode | imm26)

    @staticmethod
    def decode_branch(pc, word_bytes):
        """Decode A64 B/BL bytes back to `(link, target)` or raise ValueError."""
        if not 0 <= pc < (1 << 64) or pc % 4 != 0 or len(word_bytes) != 4:
            raise ValueError("expected aligned u64 pc and 4-byte instruction")
        word, = struct.unpack("<I", word_bytes)
        top = word >> 26
        if top not in (0x05, 0x25):
            raise ValueError(f"not an A64 B/BL instruction: 0x{word:08x}")
        imm26 = word & 0x03FF_FFFF
        if imm26 & (1 << 25):
            imm26 -= 1 << 26
        target = pc + (imm26 << 2)
        if not 0 <= target < (1 << 64):
            raise ValueError(f"decoded branch target out of u64 range: {target}")
        return top == 0x25, target

    @staticmethod
    def absolute_veneer(target):
        """Emit 16-byte A64 veneer: `ldr x16, #8; br x16; .quad target`."""
        if target < 0 or target >= (1 << 64) or target % 4 != 0:
            raise ValueError(f"invalid veneer target: {target}")
        return struct.pack("<IIQ", 0x5800_0050, 0xD61F_0200, target)

    def _entry_off(self, slot):
        return self.table_off + 8 * slot

    def entry_target(self, name):
        sym = self.symbols[name]
        return struct.unpack_from("<Q", self.buf, self._entry_off(sym.slot))[0]

    def function_bytes(self, name):
        sym = self.symbols[name]
        return bytes(self.buf[sym.body:sym.body + sym.length])

    def _alloc(self, needed, slack, tail):
        if slack < 0:
            raise ValueError("slack must be non-negative")
        cap = self.align(needed + slack)
        body = self.align(tail)
        if cap < needed or body + cap > self.code_end:
            raise ValueError("code reserve exhausted; cold rebuild required")
        return body, cap, body + cap

    def patch_batch(self, edits, *, expected_version=None, slack=16):
        """Apply an iterable of `(name, bytes)` pairs atomically; roll back on any error."""
        if expected_version is not None and expected_version != self.version:
            raise ValueError("stale image")
        if slack < 0:
            raise ValueError("slack must be non-negative")
        if not edits:
            return Stats()
        seen = set()
        staged_writes = []
        staged_syms = dict(self.symbols)
        tail = self.tail
        stats = Stats()
        for name, body in edits:
            if name in seen:
                raise ValueError(f"duplicate edit {name}")
            seen.add(name)
            if not isinstance(body, (bytes, bytearray, memoryview)):
                raise ValueError(f"expected bytes-like A64 body for {name}")
            body = bytes(body)
            if not body or len(body) % 4 != 0:
                raise ValueError(f"expected non-empty 4-byte-aligned A64 body for {name}")
            if name not in staged_syms:
                slot = len(staged_syms)
                if slot >= self.max_slots:
                    raise ValueError("no free entry slot")
                pos, cap, tail = self._alloc(len(body), slack, tail)
                staged_syms[name] = Symbol(slot=slot, body=pos, capacity=cap, length=len(body))
                staged_writes.append((pos, body))
                staged_writes.append((self._entry_off(slot), struct.pack("<Q", pos)))
                stats.relocated += 1
                stats.bytes_written += len(body)
            else:
                old = staged_syms[name]
                if len(body) <= old.capacity:
                    # Do not dirty the unreachable suffix of a shortened body.
                    staged_syms[name] = Symbol(slot=old.slot, body=old.body,
                                               capacity=old.capacity, length=len(body))
                    staged_writes.append((old.body, body))
                    stats.patched_in_place += 1
                    stats.bytes_written += len(body)
                    if len(body) < old.length:
                        stats.suffix_untouched += old.length - len(body)
                else:
                    pos, cap, tail = self._alloc(len(body), slack, tail)
                    staged_syms[name] = Symbol(slot=old.slot, body=pos,
                                               capacity=cap, length=len(body))
                    staged_writes.append((pos, body))
                    staged_writes.append((self._entry_off(old.slot), struct.pack("<Q", pos)))
                    stats.relocated += 1
                    stats.bytes_written += len(body)
        # Stage all writes into a fresh copy so even an unexpected error leaves self untouched.
        new_buf = bytearray(self.buf)
        for offset, data in staged_writes:
            new_buf[offset:offset + len(data)] = data
        new_version = sha256(new_buf).hexdigest()
        self.buf = new_buf
        self.tail = tail
        self.symbols = staged_syms
        self.version = new_version
        return stats

    def write_atomic(self, path, *, mode=None):
        target = Path(path)
        parent = target.parent
        if mode is None:
            try:
                st = os.lstat(target)
                mode = (st.st_mode & 0o777) if (st.st_mode & 0o170000) == 0o100000 else 0o600
            except FileNotFoundError:
                mode = 0o600
        with tempfile.NamedTemporaryFile(dir=parent, delete=False) as tmp:
            try:
                tmp.write(self.buf)
                tmp.flush()
                os.fchmod(tmp.fileno(), mode)
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, target)
            finally:
                if os.path.exists(tmp.name):
                    os.unlink(tmp.name)
        # Ensure directory rename durability on POSIX filesystems.
        dir_fd = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
