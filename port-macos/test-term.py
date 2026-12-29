#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the same Term evaluator under rustc and both native Rattle generators."""
import argparse
from collections import Counter
from functools import cache
import hashlib
from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
TERM = HERE / "examples/term"
MIN, MAX = -(1 << 31), (1 << 31) - 1


@cache
def trees(size):
    if size == 1:
        return [MIN, -1, 0, 1, MAX]
    result = []
    for left in range(1, size - 1):
        rest = size - 1 - left
        result.extend(product(trees(left), trees(rest)))
        for middle in range(1, rest):
            result.extend(product(trees(left), trees(middle), trees(rest - middle)))
    return result


def postfix(tree):
    if isinstance(tree, int):
        return str(tree)
    return " ".join(map(postfix, tree)) + (" +" if len(tree) == 2 else " ?")


def reference(tree, depth):
    # Operate on the generated tree before serialization, with unbounded integers.
    if not depth:
        return "exhausted"
    if isinstance(tree, int):
        return tree
    first = reference(tree[0], depth - 1)
    if isinstance(first, str):
        return first
    if len(tree) == 3:
        return reference(tree[1 if first == 0 else 2], depth - 1)
    second = reference(tree[1], depth - 1)
    if isinstance(second, str):
        return second
    value = first + second
    return value if MIN <= value <= MAX else "overflow"


def cases():
    for size in range(1, 8):
        for tree in trees(size):
            text = postfix(tree)
            for depth in range(9):
                yield f"{depth} {text}", reference(tree, depth)

    for line in ("", "0", "x 1", "33 0", "256 1", "1 2147483648", "0 -2147483649",
                 "1 1 2", "0 +", "0 1 +", "2 0 1 ?", "2 0 7 bad ?", "0 1" + " 0 +" * 4096):
        yield line, "invalid"
    for height in (31, 32, 33, 4096):
        chain = "1" + " 0 +" * (height - 1)
        yield "32 " + chain, 1 if height <= 32 else "exhausted"
    # Exactly 8192 nodes. Only the condition and zero branch need evaluating.
    yield "2 0 7 1" + " 0 +" * 4094 + " ?", 7
    overflow = f"{MAX} 1 +"
    deep = "0 0 0 + +"
    yield f"3 {overflow} {deep} +", "overflow"
    yield f"3 {deep} {overflow} +", "exhausted"
    yield f"3 1 {overflow} 9 ?", 9


def corpus():
    lines, expected = zip(*cases())
    counts = Counter(value if isinstance(value, str) else "ok" for value in expected)
    if counts != {"ok": 84776, "exhausted": 46683, "overflow": 12819, "invalid": 13}:
        raise ValueError(f"unexpected corpus: {counts}")
    rows = "".join(f"{line}\t{value}\n" for line, value in zip(lines, expected)).encode()
    if hashlib.sha256(rows).hexdigest() != "825622e6e670d53d94afc3761b0940bcdbbd734f487a052e03d312b3e3a3fd4c":
        raise ValueError("Term inputs or expected answers changed")
    return lines, expected, rows


def index_cases():
    # Keep these separate from the pinned replay corpus. The skipped subtree
    # puts the selected literal at index 4096 or 8190, and its parent one later.
    for index in (4096, 8190):
        skipped = "0" + " 0 +" * ((index - 2) // 2)
        yield f"2 1 {skipped} 17 ?", 17
    # Both vectors reach the limit before the parser rejects the extra roots.
    yield "1" + " 1" * 8192, "invalid"

    # A lazy conditional returns its last literal in two levels. Padding its
    # unused branch places the outer operator at 8191 without consuming depth.
    # The two children of + are at 8189 and 8190. For ? the condition
    # is at 8188 and each of the two runs selects a different child.
    for value, suffix, answer in ((7, "11 +", 18), (0, "7 9 ?", 7), (1, "7 9 ?", 9)):
        # Each addition contributes two tokens. Start with a four-token
        # conditional when the skipped branch needs an even number of nodes.
        padding = 8192 - 3 - len(suffix.split())
        start = "0" if padding % 2 else "0 0 0 ?"
        skipped = start + " 0 +" * ((padding - len(start.split())) // 2)
        expression = f"1 {skipped} {value} ? {suffix}"
        assert len(expression.split()) == 8192
        yield f"3 {expression}", answer
        yield f"2 {expression}", "exhausted"


def check(work, lines, expected):
    from replay_checks import check_stream

    data = ("\n".join(lines) + "\n").encode()
    wanted = "".join(f"{value}\n" for value in expected).encode()

    # Only the I/O adapter needs a Rattle-specific attribute and module lookup.
    shutil.copyfile(TERM / "term.rt", work / "term.rs")
    (work / "main.rs").write_text((TERM / "main.rt").read_text().replace("#[unconfined]\n", ""))
    for name, args in [
        ("rust", ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes", work / "main.rs", "-o"]),
        ("baseline", [HERE / "compile.sh", "--proved", TERM / "main.rt"]),
        ("optimized", [HERE / "compile.sh", TERM / "main.rt"]),
    ]:
        binary = work / name
        subprocess.run([*args, binary], check=True, timeout=180)
        result = subprocess.run([binary], input=data, capture_output=True, timeout=60, check=True)
        if result.stderr:
            raise ValueError(f"{name}: unexpected stderr {result.stderr[:240]!r}")
        if result.stdout != wanted:
            for i, (got, want) in enumerate(zip(result.stdout.splitlines(True), wanted.splitlines(True))):
                if got != want:
                    raise ValueError(f"{name}: case {i} {lines[i][:100]!r}: {got[:80]!r} != {want!r}")
            raise ValueError(f"{name}: missing or extra output")
        check_stream(binary, b"1 7", b"2 3 5 +", b"1 9", b"7\n8\n9\n")
        # Only LF ends a record. CR and form feed separate tokens, but
        # vertical tab and the UTF-8 nonbreaking space do not.
        framing = b"1\r7\r\n1\f9\n1\v7\n1\xc2\xa07\n1 7\r1 9\n\n1 8"
        result = subprocess.run([binary], input=framing, capture_output=True, timeout=10, check=True)
        if result.stderr or result.stdout != b"7\n9\ninvalid\ninvalid\ninvalid\ninvalid\n8\n":
            raise ValueError(f"{name}: unexpected record boundaries: {result!r}")
        print(f"{name}: {len(lines)} cases and streaming checks matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit-corpus", action="store_true", help="write the TSV fixture without compiling")
    lines, expected, rows = corpus()
    if parser.parse_args().emit_corpus:
        sys.stdout.buffer.write(rows)
    else:
        extra_lines, extra_expected = zip(*index_cases())
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder), lines + extra_lines, expected + extra_expected)
