#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay single-use reservations against a model that stores no balances."""
import argparse
from collections import deque
import hashlib
from pathlib import Path
from random import Random
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "examples/budget"
MAX = (1 << 64) - 1
EDGES = (0, 1, 2, MAX - 1, MAX)
EMPTY = (None, None)


# One signed integer per ticket: held is positive, committed negative,
# released zero and never issued None. All arithmetic is unbounded.
def advance(capacity, tickets, operation):
    kind, i, amount = operation
    if i >= len(tickets):
        return tickets
    old = tickets[i]
    if kind == "R":
        if old is not None or amount == 0:
            return tickets
        new = amount
    else:
        if old is None or old <= 0:
            return tickets
        new = -old if kind == "C" else 0
    proposed = tickets[:i] + (new,) + tickets[i + 1:]
    return proposed if sum(abs(t or 0) for t in proposed) <= capacity else tickets


def snapshot(capacity, tickets):
    held = sum(max(t or 0, 0) for t in tickets)
    spent = -sum(min(t or 0, 0) for t in tickets)
    yield from (capacity - held - spent, held, spent)
    for t in tickets:
        yield 0 if t is None else 1 if t > 0 else 2 if t < 0 else 3
        yield abs(t or 0)


def histories():
    # Keep one shortest prefix to every reachable state, then take every
    # outgoing edge, including refusals that leave the state unchanged.
    for capacity, count in zip((*range(5), MAX - 1, MAX), (1, 12, 24, 40, 60, 44, 60)):
        amounts = range(capacity + 2) if capacity <= 4 else EDGES
        actions = [("R", i, n) for i in range(3) for n in amounts]
        actions.extend((op, i, 0) for op in "CX" for i in range(3))
        seen = {EMPTY}
        queue = deque([(EMPTY, ())])
        while queue:
            state, prefix = queue.popleft()
            for op in actions:
                path = prefix + (op,)
                yield capacity, path
                after = advance(capacity, state, op)
                if after not in seen:
                    seen.add(after)
                    queue.append((after, path))
        if len(seen) != count:
            raise ValueError(f"unexpected state count for {capacity}: {len(seen)}")

    # Longer independent histories include interior u64 values and invalid IDs.
    rng = Random(7901)
    for _ in range(10000):
        capacity = rng.choice((*EDGES, rng.getrandbits(64)))
        ops = []
        for _ in range(12):
            kind = rng.choice("RRCX")
            i = rng.choice((0, 0, 1, 1, 2, MAX))
            n = rng.choice((*EDGES, capacity, rng.getrandbits(64))) if kind == "R" else 0
            ops.append((kind, i, n))
        yield capacity, ops


def width_histories():
    # These invalid IDs become valid if narrowed to 32, 16 or 8 bits.
    # Exercise the guards both before reservation and while a ticket is held.
    for ticket in (0, 1):
        alias = (1 << 63) + ticket
        for finish in ("C", "X"):
            yield MAX, (("R", alias, 1), ("R", ticket, (1 << 32) + 1),
                        ("C", alias, 0), ("X", alias, 0), (finish, ticket, 0))
        # A signed comparison or a truncated amount could admit this request.
        yield 1, (("R", ticket, (1 << 63) + 1), ("R", ticket, 1))


def corpus(generate=histories):
    inputs, answers = bytearray(), bytearray()
    for capacity, operations in generate():
        words = [str(capacity)]
        state = EMPTY
        for op in operations:
            words.extend(map(str, op if op[0] == "R" else op[:2]))
            after = advance(capacity, state, op)
            fields = [int(state != after), *snapshot(capacity, after)]
            answers.extend((" ".join(map(str, fields)) + "\n").encode())
            state = after
        inputs.extend((" ".join(words) + "\n").encode())
    return bytes(inputs), bytes(answers)


def check(folder, data, expected):
    from replay_checks import check_stream

    # Only Rattle needs the Drop derive and the unconfined I/O attribute.
    for name, attribute in [("budget", "#[derive(Drop)]"), ("main", "#[unconfined]")]:
        source = (EXAMPLE / (name + ".rt")).read_text()
        (folder / (name + ".rs")).write_text(source.replace(attribute + "\n", ""))
    for label, args in [
        ("rust", ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes", folder / "main.rs", "-o"]),
        ("baseline", [HERE / "compile.sh", "--proved", EXAMPLE / "main.rt"]),
        ("optimized", [HERE / "compile.sh", EXAMPLE / "main.rt"]),
    ]:
        binary = folder / label
        subprocess.run([*args, binary], check=True, timeout=180)
        result = subprocess.run([binary], input=data, capture_output=True, timeout=60, check=True)
        if result.stderr:
            raise ValueError(f"{label}: unexpected stderr {result.stderr[:240]!r}")
        if result.stdout != expected:
            for i, (got, want) in enumerate(zip(result.stdout.splitlines(True), expected.splitlines(True))):
                if got != want:
                    raise ValueError(f"{label}: operation {i} got {got!r}, expected {want!r}")
            raise ValueError(f"{label}: missing or extra output")
        check_stream(binary, b"1 R 0 1", b"1 R 1 1", b"1 R 0 1",
                     b"1 0 1 0 1 1 0 0\n1 0 1 0 0 0 1 1\n1 0 1 0 1 1 0 0\n")
        # A bare CR between operations keeps the same ledger. LF starts a new one.
        framing = b"1\rR 0 1\rR 1 1\r\n1\fR\t1 1"
        result = subprocess.run([binary], input=framing, capture_output=True, timeout=10, check=True)
        if result.stderr or result.stdout != (b"1 0 1 0 1 1 0 0\n0 0 1 0 1 1 0 0\n1 0 1 0 0 0 1 1\n"):
            raise ValueError(f"{label}: unexpected record boundaries: {result!r}")
        print(f"{label}: all snapshots and streaming checks matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit-corpus", type=Path, metavar="DIR", help="write inputs and answers without compiling")
    output = parser.parse_args().emit_corpus
    data, expected = corpus()
    if (hashlib.sha256(data).hexdigest() != "7c8bc05e5ad81e1a46a51d5a4f98cc835b4a5aa4edf37a3ab70521f05a3ff30b"
            or hashlib.sha256(expected).hexdigest() != "87682dd13596b5ba497a97cb6fc616e4b1cbb0c2f3ac9b03b326c3f973d8131f"):
        raise ValueError("budget histories or expected snapshots changed")
    if output is None:
        # Preserve the published replay hashes while exercising new regressions.
        extra, snapshots = corpus(width_histories)
        data += extra
        expected += snapshots
    print(f"{len(data.splitlines())} histories, {len(expected.splitlines())} operations")
    if output is not None:
        output.mkdir()
        (output / "histories.txt").write_bytes(data)
        (output / "snapshots.txt").write_bytes(expected)
    else:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work), data, expected)
