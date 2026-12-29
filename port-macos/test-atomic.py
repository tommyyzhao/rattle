#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run on Apple Silicon with RATTLE pointing to the freshly built compiler.

Check a linked helper, not the whole binary: std can contain other atomics.
The instruction check is decisive even when every message was delivered.
"""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
library = ["core", "os", "access", "global", "alloc", "heap", "std"]
common = ["--target", "aarch64-macos", "--library-crates", ",".join(library)]
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()


def run(*args, timeout=120):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=timeout).stdout


def code_words(binary):
    segments = run("otool", "-l", binary).decode().split("segname __RATTLE_TEXT")
    offset, size = map(int, re.search(r"fileoff (\d+)\s+filesize (\d+)", segments[1]).groups())
    with binary.open("rb") as f:
        f.seek(offset)
        return struct.unpack(f"<{size // 4}I", f.read(size))


def check_output(binary):
    expected = [("sum", "7777801475"), ("probe slots", "137 23451 123456789 7654321098")]
    for width, high in [(8, 0x81), (16, 0x8123), (32, 0x81234567), (64, 0x8123456789ABCDEF)]:
        tags = [high, 0x22, 0x33, 0x44]
        expected.append((f"u{width} loads", " ".join(map(str, tags))))
        for i in range(9):
            value = tags[i // 2] if i % 2 else 0x5A
            expected.append((f"u{width} slot {i}", str(value)))
    expected.append(("u64 ack and count", "10000 10000"))
    expected.append(("u8 ack and count", "16 10000"))
    lines = run(binary, timeout=20).splitlines(keepends=True)
    if len(lines) != len(expected):
        raise ValueError(f"{binary}: expected {len(expected)} lines, got {len(lines)}")
    for (label, value), line in zip(expected, lines):
        if line != (value + "\n").encode():
            raise ValueError(f"{binary}: {label} expected {value}, got {line!r}")


def probe_window(words, layout):
    """Check the straight-line part of helper::probe up to its fourth load."""
    # Anchor on the second distinctive immediate in helper::probe. Refuse an
    # ambiguous site or changed register allocation rather than inspecting std.
    optimized = layout == "optimized"
    anchors = [i for i, word in enumerate(words) if word == 0xD2800006 | (23451 << 5)]
    if len(anchors) != 1:
        raise ValueError(f"expected one probe anchor, got {len(anchors)}")
    start = anchors[0] - (3 if optimized else 6)
    if start < 0 or words[start] != 0xD2800006 | (137 << 5):
        raise ValueError("unexpected probe layout")
    # STLR[B/H] W6/X6,[X7] and LDAR[B/H] W0/X0,[base]. The optimized
    # generator keeps separate pointer registers across the four stores.
    bases = [0, 8, 2, 1] if optimized else [7] * 4
    stores = [0x089FFCE6 | (size << 30) for size in range(4)]
    loads = [0x08DFFC00 | (base << 5) | (size << 30) for size, base in enumerate(bases)]
    # These offsets are relative to the first immediate.
    offsets = {
        "baseline": [4, 10, 16, 22, 26, 34, 42, 50],
        "specialized": [4, 10, 16, 22, 24, 30, 36, 42],
        "optimized": [1, 4, 8, 13, 14, 16, 18, 20],
    }[layout]
    if start + offsets[-1] >= len(words):
        raise ValueError("truncated probe")
    expected = dict(zip(offsets, stores + loads))
    window = words[start:start + offsets[-1] + 1]
    for offset, word in enumerate(window):
        if offset in expected:
            if word != expected[offset]:
                raise ValueError(f"expected {expected[offset]:#010x} at probe word {offset}, got {word:#010x}")
            continue
        # All checked additions come after the fourth load. No branch or
        # extra atomic belongs between the accesses, even on a panic path.
        if word & 0xFF80001F in (0xD2800006, 0xF2800006):  # MOVZ/MOVK X6
            continue
        if optimized and word & 0xFFE0FFE0 == 0xAA0003E0:  # MOV Xd, Xm
            continue
        if not optimized:
            if word & 0xFFE00FFF in (0xF84000A7, 0xF84000A0, 0xF80000A0):  # LDUR/STUR via X5
                continue
            if word in (0xD3401C00, 0xD3403C00, 0xD3407C00):  # widen X0
                continue
        raise ValueError(f"unexpected instruction {word:#010x} at probe word {offset}")
    return window


def check(binary, layout):
    run("codesign", "-v", binary)
    try:
        window = probe_window(code_words(binary), layout)
    except ValueError as error:
        raise ValueError(f"{binary}: {error}") from error
    # Negative controls use copies of the actual words, never executable files.
    for change, sample in (
        ("truncated", window[:-1]),
        ("displaced final load", window[:-1] + (0xD503201F, window[-1])),
        ("extra ordered load", window[:2] + (window[-1],) + window[3:]),
        ("conditional branch", window[:2] + (0x54000040,) + window[3:]),
        ("duplicate anchor", window + window),
    ):
        try:
            probe_window(sample, layout)
        except ValueError:
            continue
        raise ValueError(f"{binary}: accepted {change} in {layout} probe")
    check_output(binary)
    print(f"{binary.name} in {binary.parent.name}: eight ordered accesses, four tag checks, 10000 messages each with u64 and u8 tags")


def check_decline(fast, declining):
    """Recompile just the helper with an optimizer that always declines."""
    args = ["object", *common, "--crate-name", "helper", "-O3", "--unproved",
            fast / "helper.bodies", *(fast / (n + ".bodies") for n in library)]
    reference = fast / "reference.object"
    run(compiler, *args, "--output", reference)
    if reference.read_bytes() != (fast / "helper.object").read_bytes():
        raise ValueError("could not reproduce the optimized helper")
    forced = fast / "declined.object"
    report = subprocess.run([declining, *args, "--output", forced], capture_output=True,
                            check=True, timeout=120)
    if (b"`helper::probe` is left to the baseline generator" not in report.stderr
            or forced.read_bytes() == reference.read_bytes()):
        raise ValueError(f"expected a generator decline for helper::probe, got {report.stderr[:512]!r}")
    link_helper(fast, forced, fast / "forced-demo")


def link_helper(fast, helper, binary):
    run(compiler, "link", *common, "--unproved", "--crate-name", "demo", "--output", binary,
        *(fast / (name + ".object") for name in library), helper, fast / "demo.object")
    binary.chmod(0o700)
    check(binary, "specialized")


def main(root):
    ordinary, fast, specialized = [root / n for n in ("baseline", "optimized", "specialized")]
    for out, flags in [(ordinary, []), (fast, ["-O3"]), (specialized, ["-O3", "--proved"])]:
        run(sys.executable, here / "native.py", out, "demo",
            "--extra", f"helper={here}/atomic/helper/lib.rt,core,std",
            "--extra", f"demo={here}/atomic/demo/main.rt,core,std,helper", *flags)
        check(out / "demo", out.name)

    # Hold caller and std fixed and swap only the helper generator. A source
    # baseline helper would have an incompatible version. Use identical MIR.
    if (fast / "helper.bodies").read_bytes() != (specialized / "helper.bodies").read_bytes():
        raise ValueError("different helper inputs")
    link_helper(fast, specialized / "helper.object", root / "mixed")
    if declining := os.environ.get("RATTLE_DECLINING"):
        check_decline(fast, Path(declining).resolve())


if __name__ == "__main__":
    os.environ.setdefault("RATTLE_JOBS", "2")
    with tempfile.TemporaryDirectory(prefix="rattle-atomic-") as work:
        main(Path(work))
