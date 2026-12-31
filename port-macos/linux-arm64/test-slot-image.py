#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit and rollback tests for slot_image.py."""
from pathlib import Path
import struct
import tempfile

from slot_image import SlotImage


def refuse(fn, msg):
    try:
        fn()
    except ValueError as err:
        if msg not in str(err):
            raise ValueError(f"expected {msg!r}, got {err!r}") from err
    else:
        raise AssertionError(f"expected ValueError containing {msg!r}")


def main():
    img = SlotImage(max_slots=4, code_reserve=128)
    v0 = img.version
    f1 = b"\x01\x00\x00\xd2\xc0\x03\x5f\xd6"  # 8 B
    f2 = b"\x02\x00\x00\xd2\xc0\x03\x5f\xd6"  # 8 B
    st = img.patch_batch([("f1", f1), ("f2", f2)], expected_version=v0, slack=8)
    assert (st.relocated, st.patched_in_place) == (2, 0)
    assert img.function_bytes("f1") == f1
    old_f1_target = img.entry_target("f1")
    old_f2_target = img.entry_target("f2")

    # Verify dispatch stub encoding matches verify-shims.py (`ldr x16, [x27, #8*slot]; br x16`).
    ldr, br = struct.unpack("<II", SlotImage.dispatch_stub(3))
    assert (ldr, br) == (0xF9400F70, 0xD61F0200)
    refuse(lambda: SlotImage.dispatch_stub(4096), "out of LDR unsigned-offset range")
    refuse(lambda: SlotImage(max_slots=4097, code_reserve=128), "invalid slot image geometry")

    # Verify ARM64 B/BL encoding, exact u64 and +/-128 MiB boundaries, and 16-byte veneer.
    for link in (False, True):
        for delta in (-(1 << 27), -4, 0, 4, (1 << 27) - 4):
            pc = 0x1000_0000
            word = SlotImage.encode_branch(pc, pc + delta, link=link)
            assert SlotImage.decode_branch(pc, word) == (link, pc + delta)
    refuse(lambda: SlotImage.encode_branch(-4, 0), "fit in u64")
    refuse(lambda: SlotImage.encode_branch(1 << 64, (1 << 64) + 4), "fit in u64")
    refuse(lambda: SlotImage.decode_branch(0, SlotImage.encode_branch(0x1000, 0x0FF8)), "out of u64 range")
    refuse(lambda: SlotImage.encode_branch(0x1000_0000, 0x1000_0000 + (1 << 27)), "signed 26-bit range")
    refuse(lambda: SlotImage.encode_branch(0x1000_0000, 0x1000_0000 - (1 << 27) - 4), "signed 26-bit range")
    refuse(lambda: SlotImage.encode_branch(0x1000_0002, 0x1000_0004), "4-byte aligned")
    veneer = SlotImage.absolute_veneer(0x0040_1234)
    assert struct.unpack("<IIQ", veneer) == (0x5800_0050, 0xD61F_0200, 0x0040_1234)
    refuse(lambda: SlotImage.absolute_veneer(0x0040_1232), "invalid veneer target")

    # Shortening f1 patches in place without dirtying the unreachable suffix.
    f1_short = b"\x09\x00\x00\xd2"  # 4 B
    v1 = img.version
    st2 = img.patch_batch([("f1", f1_short)], expected_version=v1)
    assert st2.patched_in_place == 1 and st2.relocated == 0 and st2.suffix_untouched == 4
    assert img.entry_target("f1") == old_f1_target
    assert img.buf[old_f1_target + 4:old_f1_target + 8] == f1[4:8]

    # Growing f1 beyond capacity relocates it and leaves f2 untouched.
    f1_big = b"\x1f\x20\x03\xd5" * 8  # 32 B > capacity 16
    v2 = img.version
    st3 = img.patch_batch([("f1", f1_big)], expected_version=v2, slack=0)
    assert st3.relocated == 1 and img.entry_target("f1") != old_f1_target
    assert img.entry_target("f2") == old_f2_target and img.function_bytes("f2") == f2

    # Failure cases roll back cleanly with zero state mutation.
    v3 = img.version
    snapshot = bytes(img.buf)
    refuse(lambda: img.patch_batch([("f1", f1)], expected_version=v1), "stale image")
    refuse(lambda: img.patch_batch([("f1", f1), ("f1", f2)]), "duplicate edit")
    refuse(lambda: img.patch_batch([("f3", f1)], slack=-8), "non-negative")
    refuse(lambda: img.patch_batch([("f1", f1), ("f3", "BBBB")]), "bytes-like")
    refuse(lambda: img.patch_batch([("f2", f2), ("f3", b"\x1f\x20\x03\xd5" * 30)]), "code reserve exhausted")
    assert img.version == v3 and bytes(img.buf) == snapshot

    # Atomic file write preserves existing file permissions.
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "slots.bin"
        out.write_bytes(b"old")
        out.chmod(0o644)
        img.write_atomic(out)
        assert out.read_bytes() == snapshot
        assert (out.stat().st_mode & 0o777) == 0o644

    print("slot_image transactional patch, suffix preservation, stub encoding and rollback tests passed")


if __name__ == "__main__":
    main()
