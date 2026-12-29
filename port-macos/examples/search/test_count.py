# SPDX-License-Identifier: Apache-2.0
"""Compare count_lines with a byte oracle and the host grep on ordinary text."""
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile


def cases():
    for data in (b"", b"\n", b"x", b"xx", b"x\nx\n", b"xxx\n\nx",
                 b"x\r\nx", b"X\n", b"\0x\n\xffx", b"x" * 200000 + b"\nx"):
        yield "x", data
    yield "-n", b"-no\n-n"
    yield "abc", b"ab\nc"
    yield "aaaab", b"a" * 200000 + b"b"
    yield "ababac", b"ababababac\nababab"
    # Carry a long prefix over two reads, then reject it at LF. A later
    # complete match spanning a read boundary must still count just once.
    yield "a" * 4095 + "b", b"a" * 131072 + b"\nb\n" + b"a" * 65536 + b"b" + b"a" * 4095 + b"b"
    for pattern in ("needle", "日本語", "café"):
        raw = pattern.encode()
        for split in range(len(raw) + 1):
            pad = b"." * (65536 - split)
            yield pattern, pad + raw + pad + raw + b"\n" + raw
            if 0 < split < len(raw):
                yield pattern, pad + raw[:split] + b"\n" + raw[split:]
    # Change first-byte density at the buffer boundary, with a partial
    # match or an already counted line carried in either direction.
    for left, right in [(b"a", b"."), (b".", b"a")]:
        yield "ab", left * 65535 + b"ab" + right * 256 + b"ab"
        yield "ab", b"ab" + left * 65534 + right * 256 + b"ab"
        yield "ab", left * 65535 + b"a\n" + right * 256 + b"b"
    # Many starts, rare ends. The last byte can also occur inside the
    # pattern. Keep the suffix after a miss and through a scalar fallback.
    for pattern in ("needle", "aaaaab", "ababab", "aéé"):
        raw = pattern.encode()
        for split in range(1, len(raw)):
            head = raw[:1] * (65536 - split) + raw[:split]
            tail = raw[split:] + raw[:1] * 512
            yield pattern, head + tail + raw + b"\n" + raw
            yield pattern, head + b"\n" + tail
    yield "needle", b"n" * 128 + b"e" * 65536 + b"needle\nneedle"
    yield "ab", b"a" * 4096 + b"b" + b"a" * 131072 + b"b\nab"
    yield "aaab", b"a" * 300 + b"\n" + b"aab" + b"ba" * 70 + b"aaab"
    # Each miss ends in b, but lacks the preceding c. Straddle the
    # four-short-search cutoff and put a real match on either side of LF.
    for gap in (23, 24, 25):
        miss = b"a" * (gap + 2) + b"b"
        for repeats in (3, 4, 5):
            yield "acb", miss * repeats + b"acb" * 60 + b"\nac\nbacb"
    # More than one short read's worth of prefix can survive a miss.
    pattern = "ab" * 100 + "c"
    for split in (1, 127, 128, 129, 200):
        raw = pattern.encode()
        head = b"a" * (65536 - split) + raw[:split]
        yield pattern, head + raw[split:] + b"\n" + raw
        yield pattern, head + b"\n" + raw[split:]
    for pattern in ("ab", "aa", "é"):
        raw = pattern.encode()
        for line in (raw + b"aaaaa", b"aaaaa" + raw, raw * 3):
            yield pattern, (line + b"\n") * 10000 + line
    rng = random.Random(11)
    for _ in range(40):
        yield "".join(rng.choices("ab", k=rng.randrange(1, 12))), bytes(rng.choices(b"ab\n", k=2048))


def check(exe):
    checked = comparisons = 0
    with tempfile.TemporaryFile() as source:
        for pattern, data in cases():
            raw = pattern.encode()
            count = sum(raw in line for line in data.split(b"\n"))
            want = (int(count == 0), f"{count}\n".encode(), b"")
            source.seek(0)
            source.truncate()
            source.write(data)
            source.seek(0)
            p = subprocess.run([exe, pattern], stdin=source, capture_output=True, timeout=10)
            assert (p.returncode, p.stdout, p.stderr) == want, (checked, pattern, p, want)
            checked += 1
            if data.isascii() and b"\0" not in data:
                source.seek(0)
                g = subprocess.run(["grep", "-F", "-c", "-e", pattern], stdin=source,
                                   env={**os.environ, "LC_ALL": "C"}, capture_output=True, timeout=10)
                assert (g.returncode, g.stdout, g.stderr) == want, (checked, g, want)
                comparisons += 1
    for args in ([], [""], ["a\nb"], ["a", "b"], [b"\xff"]):
        p = subprocess.run([exe, *args], input=b"x", capture_output=True, timeout=10)
        assert p.returncode == 2 and not p.stdout and p.stderr, p
    print(f"{checked} byte cases, {comparisons} grep comparisons and five usage errors passed")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    check(Path(sys.argv[1]).resolve())
