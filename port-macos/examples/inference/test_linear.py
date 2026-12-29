# SPDX-License-Identifier: Apache-2.0
"""Compare all scores and winning classes against unbounded Python integer arithmetic."""
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

LOW = -(1 << 31)
HIGH = (1 << 31) - 1


def batch(weights, biases, rows):
    width = len(rows[0])
    assert all(len(row) == width for row in weights + rows)
    assert len(weights) == len(biases)
    header = struct.pack("<HHH", len(rows), width, len(weights))
    coefficients = b"".join(struct.pack("<i", b) for b in biases)
    coefficients += bytes(w & 255 for row in weights for w in row)
    return header + coefficients + b"".join(bytes(row) for row in rows)


def oracle(weights, biases, rows):
    out = bytearray()
    for row in rows:
        scores = []
        for w, value in zip(weights, biases):
            for x, y in zip(w, row):
                value += x * y
                if not LOW <= value <= HIGH:
                    return None
            scores.append(value)
            out.extend(struct.pack("<i", value))
        out.extend(struct.pack("<H", scores.index(max(scores))))
    return bytes(out)


def fixtures():
    yield [[0], [0]], [LOW, LOW], [[255]]
    yield [[-1], [2], [1]], [0, -1, 0], [[1], [0], [255]]
    yield [[1, -1]], [HIGH], [[0, 0], [1, 1]]
    yield [[-1, 1]], [LOW], [[1, 1]]
    yield [[1, -1], [-1, 1]], [HIGH - 1, LOW + 1], [[1, 1], [0, 1]]
    # Exercise both sides of the bias margin with the largest negative product.
    margin = 128 * 255
    yield [[-128], [127]], [LOW + margin, HIGH - margin], [[255]]
    yield [[-128]], [LOW + margin - 1], [[255]]
    yield [[-128] * 65535, [127] * 65535], [0, 0], [[255] * 65535]
    # At maximum width, hit i32::MIN exactly and then cross it by one.
    width = 65535
    lower = LOW + width * margin
    yield [[-128] * width, [127] * width], [lower, HIGH - width * margin], [[255] * width]
    yield [[-128] * width], [lower - 1], [[255] * width]
    # Two classes per weight block and one class left over. Check both a
    # tie across blocks and a winner in the final partial block.
    weights = [[w] * 32768 for w in (-1, 2, 0, 2, 1)]
    yield weights, [0] * 5, [[1] * 32768]
    yield weights, [0] * 4 + [40000], [[1] * 32768]
    yield weights, [0] * 4 + [HIGH], [[1] * 32768]
    # Score two classes per block. Later blocks repeat the first two
    # classes. The winner depends on the row and may be in the last block.
    wide = [[w] * 32768 for w in (-1, 2, 0, 2, -1, 1, 0)]
    rows = [bytes([v]) * 32768 for v in (0, 1, 3, 255, 2)]
    for count in (2, 3, 4, 5):
        yield wide, [200000, 0, 0, 0, 200000, 0, 200001], rows[:count]
    # Only the last row overflows, in the final partial block.
    yield wide[:-1] + [[1] * 32768], [0] * 6 + [HIGH - 100000], rows[:4]
    # At the file-mode cutoff, each group holds 16 classes. Class 32
    # wins for small inputs and ties for first place must keep class 0.
    blocks = [[1] * 4096] * 32 + [[0] * 4096]
    varied = [bytes([i]) * 4096 for i in range(17)]
    for count in (16, 17):
        yield blocks, [0] * 32 + [8192], varied[:count]
    # Only the last input overflows in the last group of a 16-row batch.
    yield blocks[:-1] + [[1] * 4096], [0] * 32 + [HIGH - 14 * 4096], varied[:16]
    # 255 rows fit in 64 KiB. Vary every row and leave one in the final block.
    yield [[1] * 257, [-1] * 257], [-100, 200], [bytes([i]) * 257 for i in range(256)]
    # Exercise every signed/unsigned byte pair in both vector lanes and a tail.
    # Two products can overflow i16 even though each individual product fits.
    yield [[w] * 33 for w in range(-128, 128)], [0] * 256, [[x] * 33 for x in range(256)]
    rng = random.Random(29)
    for width in (1, 7, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 257):
        weights = [[rng.randrange(-128, 128) for _ in range(width)] for _ in range(11)]
        biases = [rng.randrange(-10000, 10001) for _ in weights]
        yield weights, biases, [rng.randbytes(width) for _ in range(13)]


def check(exe, path):
    def run(data, want, error=None):
        p = subprocess.run([exe], input=data, capture_output=True, timeout=10)
        path.write_bytes(data)
        f = subprocess.run([exe, "--file", path], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        assert (f.returncode, f.stdout, f.stderr) == (p.returncode, p.stdout, p.stderr), f
        if want is None:
            assert p.returncode == 1 and not p.stdout and p.stderr, p
            if error:
                assert error in p.stderr, p
        else:
            assert (p.returncode, p.stdout, p.stderr) == (0, want, b""), p

    for n, args in enumerate(fixtures(), 1):
        run(batch(*args), oracle(*args), b"score overflow")
    valid = batch([[1, 2]], [0], [[3, 4]])
    for end in range(len(valid)):
        run(valid[:end], None)
    run(valid + b"x", None)
    # The first product overflows, but a late length error takes priority.
    overflow = batch([[1] * 257], [HIGH], [bytes([1]) * 257] * 256)
    run(overflow, None, b"score overflow")
    run(overflow[:-1], None, b"wrong batch length")
    run(overflow + b"x", None, b"wrong batch length")
    # A late error in a multi-row file must not publish earlier rows.
    overflow = batch([[1] * 32768] * 7, [0] * 6 + [HIGH], [bytes(32768)] * 3 + [bytes([1]) * 32768])
    run(overflow, None, b"score overflow")
    run(overflow[:-1], None, b"wrong batch length")
    run(overflow + b"x", None, b"wrong batch length")
    for shape in [(0, 1, 1), (1, 0, 1), (1, 1, 0), (65535, 65535, 65535)]:
        run(struct.pack("<HHH", *shape), None, b"dimensions")
    for shape in [(65535, 512, 1), (2048, 1, 1024)]:
        run(struct.pack("<HHH", *shape), None, b"too large")
    for args, status in [(["--file"], 2), (["--file", path.parent], 1),
                         (["--file", path.with_name("missing")], 1)]:
        result = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        assert result.returncode == status and result.stderr and not result.stdout, result
    print(f"{exe.name}: stdin and file passed {n} score and overflow cases plus input checks")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    if len(sys.argv) < 2:
        sys.exit("usage: test_linear.py EXE ...")
    with tempfile.TemporaryDirectory() as tmp:
        for arg in sys.argv[1:]:
            check(Path(arg).resolve(), Path(tmp) / "input batch")
