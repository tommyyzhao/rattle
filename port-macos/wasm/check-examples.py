# SPDX-License-Identifier: Apache-2.0
"""Compile repository examples and run the existing replay checks through Node."""
from hashlib import sha256
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import tempfile

port = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(port))
cli = Path(sys.argv[1]).resolve() / "rattle.mjs"
examples = ("term", "budget", "rate", "handles")


def check_rate(suite, binary):
    # Check the indivisible, deadline-sensitive messages before the bulk run.
    suite["check_batches"](binary)
    # Match test-rate.py's pinned corpus and arbitrary-precision inequality.
    # The valid lines have no state in common. The separate invalid-input
    # and split-field batches above must each stay in a single process.
    scale = suite["SCALE"]
    data = bytearray()
    expected = bytearray()
    actual = bytearray()
    start = 0
    for n, d, limit in suite["cases"]():
        data.extend(f"{n} {d} {limit}\n".encode("ascii"))
        expected.append(2 if d == 0 or limit > scale else int(n * scale <= d * limit))
        if len(expected) % 10_000 == 0:
            actual.extend(subprocess.check_output([binary], input=bytes(data[start:]), timeout=60))
            start = len(data)
            if actual != expected:
                raise ValueError(f"wrong rate decisions at or before row {len(expected)}")
    if start < len(data):
        actual.extend(subprocess.check_output([binary], input=bytes(data[start:]), timeout=60))
    if sha256(data).hexdigest() != "98805e1d1cfb8a4dd5a2aed7267d4a323c3f7e6cbd421d262d689b8c6a083ef0":
        raise ValueError("rate input corpus changed")
    if len(expected) != 183377 or sha256(expected).hexdigest() != "22ae3f316c6cac0af18f149ceccc9808eeb3eb9172bdf6ae681341c57f56c554":
        raise ValueError("unexpected rate reference corpus")
    if actual != expected:
        raise ValueError("wrong rate decisions")
    print(len(actual), "rate decisions matched")


def check(name, work):
    if name not in examples:
        raise ValueError(f"expected one of {examples}")
    source = port / "examples" / name
    if name == "rate":
        source = source / "guard.rt"
    wasm = work / (name + ".wasm")
    subprocess.run(["node", cli, "compile", source, wasm], check=True, timeout=420)
    # The reference suites start an executable by pathname and use real pipes.
    binary = work / name
    command = shlex.join(["node", str(cli), "run", "--stdin", str(wasm)])
    binary.write_text(f"#!/bin/sh\nexec {command}\n")
    binary.chmod(0o700)
    if name == "handles":
        output = subprocess.check_output([binary], input=b"", timeout=10)
        if output != b"255 generations, 0 live handles\n":
            raise ValueError(f"unexpected ledger output {output!r}")
        print(output.decode(), end="")
        return
    suite = runpy.run_path(str(port / f"test-{name}.py"))
    if name == "term":
        lines, answers, _ = suite["corpus"]()
        extra, expected = zip(*suite["index_cases"]())
        # Each line is independent. Keep the native suite's per-run deadline,
        # framing, streaming and byte comparisons even on slower interpreters.
        suite["check"](work, extra, expected, binaries=[binary])
        for start in range(0, len(lines), 10_000):
            batch = slice(start, start + 10_000)
            suite["check"](work, lines[batch], answers[batch], binaries=[binary])
        print(len(lines) + len(extra), "term records in total")
    elif name == "budget":
        data, answers = suite["corpus"]()
        extra, expected = suite["corpus"](suite["width_histories"])
        suite["check"](work, extra, expected, binaries=[binary])
        # Start each batch at a new ledger, never in the middle of a history.
        histories = data.splitlines(keepends=True)
        snapshots = answers.splitlines(keepends=True)
        offset = 0
        for start in range(0, len(histories), 1000):
            batch = b"".join(histories[start:start+1000])
            count = sum(word in (b"R", b"C", b"X") for word in batch.split())
            wanted = b"".join(snapshots[offset:offset+count])
            suite["check"](work, batch, wanted, binaries=[binary])
            offset += count
        if offset != len(snapshots):
            raise ValueError("unmatched budget history")
        print(offset + len(expected.splitlines()), "budget transitions in total")
    else:
        check_rate(suite, binary)


for example in sys.argv[2:] or examples:
    with tempfile.TemporaryDirectory() as directory:
        check(example, Path(directory).resolve())
