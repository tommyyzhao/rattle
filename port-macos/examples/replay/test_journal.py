# SPDX-License-Identifier: Apache-2.0
"""Check the journal against the independent workflow grammar and Python CRC-32."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

from test_replay import histories


def encode(history):
    data = bytearray()
    for i in range(0, len(history), 2):
        header = struct.pack("<cBB2s", b"R", 1, i // 2, history[i:i+2].encode())
        data += header + struct.pack("<I", zlib.crc32(header))
    return bytes(data)


def check(exe, path):
    valid = histories()

    def call(*args, want=None):
        p = subprocess.run([exe, path, *args], capture_output=True, timeout=10)
        if want is None:
            assert p.returncode == 1 and p.stderr and not p.stdout, p
        else:
            assert p.returncode == 0 and not p.stderr, p
            assert p.stdout == (valid[want] + "\n").encode(), (p, want)

    call(want="")
    bad = subprocess.run([exe, path, b"S\xff"], capture_output=True, timeout=10)
    assert bad.returncode == 2 and not bad.stdout and bad.stderr and not path.exists(), bad
    call("S2")
    assert not path.exists()
    for history in valid:
        if history:
            path.write_bytes(encode(history[:-2]))
            call(history[-2:], want=history)
            assert path.read_bytes() == encode(history)
        call(want=history)

    longest = max(valid, key=len)
    whole = encode(longest)
    assert len(whole) == 15 * 9
    for cut in range(len(whole)):
        path.write_bytes(whole[:cut])
        pos = 2 * (cut // 9)
        call(want=longest[:pos])
        assert path.read_bytes() == whole[:cut]
        call(longest[pos:pos+2], want=longest[:pos+2])
        assert path.read_bytes() == whole[:cut // 9 * 9 + 9]

    def reject(damaged, event="S1"):
        path.write_bytes(damaged)
        call()
        assert path.read_bytes() == damaged
        call(event)
        assert path.read_bytes() == damaged

    for i in range(len(whole)):
        reject(whole[:i] + bytes([whole[i] ^ 1]) + whole[i+1:])
    for size in range(1, 9):
        reject(whole[:size-1] + b"\xff")
    for damaged in [whole + b"R", whole * 2, encode("S2"), encode("T1"),
                    encode("S1S1"), encode("C1") + b"R", encode("S1") * 2]:
        reject(damaged)

    # At each cut, flip every available bit of the next record. Before
    # the checksum, a changed event can still be a legal torn prefix.
    prefix = "S1"
    base = encode(prefix)
    record = encode(prefix + "S2")[len(base):]
    possible = [encode(h)[len(base):] for h in valid
                if h.startswith(prefix) and len(h) == len(prefix) + 2]
    accepted = []
    for size in range(1, len(record) + 1):
        for bit in range(8 * size):
            tail = bytearray(record[:size])
            tail[bit // 8] ^= 1 << (bit % 8)
            data = base + tail
            if size < len(record) and any(r.startswith(tail) for r in possible):
                accepted.append((size, bit))
                path.write_bytes(data)
                call(want=prefix)
                assert path.read_bytes() == data
                call("S2", want=prefix + "S2")
                assert path.read_bytes() == base + record
            else:
                reject(data, "S2")
    assert accepted == [(4, 28), (5, 28)]  # S becomes C before the first CRC byte.

    # No prefix of another record is legal after a terminal state.
    for done in ["S1S2S3", "C1", "F1T2F2T3F3"]:
        finished = encode(done)
        extra = encode(done + "S4")[len(finished):]
        for size in range(1, len(extra) + 1):
            reject(finished + extra[:size])

    # An invalid append must leave a recoverable partial record intact.
    torn = encode("S1F2")[:-1]
    path.write_bytes(torn)
    call("S1")
    assert path.read_bytes() == torn
    call("S2", want="S1S2")
    assert path.read_bytes() == encode("S1S2")

    # Writers presenting the same completion must not both report success.
    path.unlink()
    writers = [subprocess.Popen([exe, path, "S1"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE) for _ in range(2)]
    for writer in writers:
        writer.communicate(timeout=10)
    assert sorted(w.returncode for w in writers) == [0, 1]
    assert path.read_bytes() == encode("S1")
    call(want="S1")
    print(f"{len(valid)} histories, {len(whole)} cuts and byte flips, "
          "360 final-record mutations, terminal tails and writers passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp) / "events")
