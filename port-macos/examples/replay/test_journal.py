# SPDX-License-Identifier: Apache-2.0
"""Check the journal against the independent workflow grammar and Python CRC-32."""
import fcntl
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

    # A replacement may itself tear. Once the old tail is truncated, all
    # earlier cuts with the same complete prefix lead to the same byte image.
    siblings = {}
    for history in valid:
        if history:
            siblings.setdefault(history[:-2], []).append(history)
    retries = 0
    for prefix, choices in siblings.items():
        for index, history in enumerate(choices):
            # Start with a different legal event missing its last CRC byte.
            other = choices[index - 1]
            assert other != history
            path.write_bytes(encode(other)[:-1])
            event = history[-2:]
            call(event, want=history)
            committed = path.read_bytes()
            assert committed == encode(history)

            # Lost acknowledgement after a complete write. Replaying the
            # exact event must fail without advancing the workflow twice.
            call(event)
            assert path.read_bytes() == committed
            for cut in range(9):
                # Crash just after truncation, or part way through writing
                # the replacement. Retry from that image in a fresh process.
                path.write_bytes(committed[:len(committed) - 9 + cut])
                call(event, want=history)
                assert path.read_bytes() == committed, (prefix, event, cut)
                retries += 1
    assert retries == (len(valid) - 1) * 9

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

    # Deduplicate the shared record header for siblings in the grammar.
    partial = {}
    for history in valid:
        if history:
            complete = encode(history)
            for missing in range(1, 9):
                partial[complete[:-missing]] = history[:-2]
    assert len(partial) == 1040
    for data, prefix in partial.items():
        path.write_bytes(data)
        call(want=prefix)
        assert path.read_bytes() == data

    # Race file creation, then queue conflicting writers behind an existing
    # lock. The winner may replace a torn event with a different legal one.
    def race(initial, events):
        path.unlink()
        writers = []
        try:
            def launch():
                for event in events:
                    writers.append(subprocess.Popen([exe, path, event], stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE))
            if initial is None:
                launch()
            else:
                path.write_bytes(initial)
                with path.open("r+b") as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    launch()
                    try:
                        writers[0].wait(timeout=0.1)
                    except subprocess.TimeoutExpired:
                        pass
                    assert all(w.poll() is None for w in writers)
                    assert path.read_bytes() == initial
            results = [w.communicate(timeout=10) for w in writers]
            statuses = [w.returncode for w in writers]
            assert sorted(statuses) == [0, 1], (statuses, results)
            won = statuses.index(0)
            event = events[won]
            assert results[won] == ((valid[event] + "\n").encode(), b"")
            assert not results[1-won][0] and results[1-won][1]
            assert path.read_bytes() == encode(event)
            call(want=event)
        finally:
            for writer in writers:
                if writer.poll() is None:
                    writer.kill()
                writer.communicate()

    race(None, ("S1", "S1"))
    race(b"", ("S1", "F1"))
    race(encode("S1")[:4], ("S1", "F1"))
    print(f"{len(valid)} histories, {len(whole)} cuts and byte flips, "
          f"360 final-record mutations, {len(partial)} partial records, {retries} interrupted retries, "
          f"{len(valid) - 1} lost acknowledgements, terminal tails and writers passed")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp) / "events")
