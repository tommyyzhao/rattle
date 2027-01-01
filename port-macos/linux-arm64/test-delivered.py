#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that each regenerated leaf proof reads its own executable bytes."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

import verified
import verified_call
from verified import HERE, IMAGES, LEAVES


def test(kit, checker, root):
    modules = {}
    controls = []
    for nested, filename in ((False, "offset.rt"), (True, "nested.rt")):
        source = (HERE / filename).read_bytes()
        api = verified_call if nested else verified
        path = root / "verified.rt"
        if nested:
            helper, caller, _, _, _, combined, _ = api.parse(source)
            option = ["--word-call", caller, helper]
        else:
            combined = api.prepare(source)
            helper, = LEAVES["functions"](combined.decode())
            option = ["--word-entry", helper]
        path.write_bytes(combined)
        symbol = f"{verified.CRATE}::{helper}".encode()
        for compact in (False, True):
            prefix = ("Call" if nested else "Single") + ("Compact" if compact else "Full")
            dest = root / prefix
            subprocess.run([kit / "compile-native.sh", *(option if compact else ["--strict"]),
                            path, dest], check=True, timeout=180)
            raw = dest.read_bytes()
            if nested:
                files = api.derive_compact(source, raw) if compact else api.derive(source, raw)
            else:
                files = api.derive(source, raw, exact=True, compact=compact)
            result = api.machine_modules(files, prefix=prefix)
            if result[prefix + "Leaf"][1] != (3 if compact else 4):
                raise ValueError(f"missing leaf obligations for {prefix}")
            if result[prefix + "Program"][1] != 2:
                raise ValueError(f"missing host frame for {prefix}")
            modules.update(result)
            # Freeze the original placed theorem. Change only the ELF used
            # to discharge its premises, independently of the process proof.
            if not compact:
                pc, _ = LEAVES["symbols"](raw, {symbol: None})[symbol]
                controls.append((prefix, api, files, "linked.elf", pc, "loaded_0"))
            if nested:
                # Follow BL in the actual program, independent of the
                # verifier's count of words after the helper.
                start = IMAGES["HEADER"] + 15 * 4
                body = files["program"][start:]
                calls = [(i, w) for i, (w,) in enumerate(struct.iter_unpack("<I", body))
                         if w >> 26 == 0x25]
                (i, word), = calls
                offset = start + 4 * (i + (word & 0x3FFFFFF))
            else:
                offset = IMAGES["HEADER"] + 14 * 4
            controls.append((prefix, api, files, "program", offset, "delivered_0"))
    LEAVES["check_modules"](checker, modules)
    print("checked four program layouts and their leaf proofs", flush=True)
    # Change the destination of MOVZ in both the ELF and its trace.
    # Only the host frame is perturbed here. The original functional
    # theorem stays intact, so it cannot mask a missing register check.
    scratch = {}
    for prefix, old, new in (("SingleFull", "0xD2800000", "0xD280001B"),  # read X27
                             ("CallFull", "0xD2800808", "0xD280081C"),  # write X28
                             ("CallFull", "0xB5000060, 0xD2800BA8", "0xB5000060, 0xD2800BBB"),
                             ("SingleCompact", "0xD2800FC0", "0xD2800FDB"),  # exit 126
                             ("CallCompact", "0xD2800FA0", "0xD2800FBC")):  # exit 125
        program, count = modules[prefix + "Program"]
        body, marker, frame = program.partition("pub host_frame :")
        if not marker or frame.count(old) != 2:
            raise ValueError(f"expected file and trace witnesses for {old}")
        # The same change with X26 must still reach the syscall and
        # satisfy the frame. This rules out a rejection just for a bad
        # fetch or an unsupported instruction. No altered ELF is run.
        head, _, mov = new.rpartition("0x")
        allowed = head + f"0x{(int(mov, 16) & ~31) | 26:08X}"
        scratch[f"Scratch{len(scratch)}"] = (body + marker + frame.replace(old, allowed), count)
        LEAVES["expect_rejection"](checker, body + marker + frame.replace(old, new), count, "host_frame")
        print(f"{prefix} rejected host clobber {old} -> {new}", flush=True)
    LEAVES["check_modules"](checker, scratch)
    print("all five X26 controls retained the host frame", flush=True)
    for prefix, api, files, key, offset, expected in controls:
        data = bytearray(files[key])
        data[offset] ^= 1
        module, count = api.leaf_module({**files, key: bytes(data)})
        LEAVES["expect_rejection"](checker, module, count, expected)
        print(f"{prefix} rejected changed {key} at {expected}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(args.kit.resolve(), args.checker.resolve(), Path(tmp))
