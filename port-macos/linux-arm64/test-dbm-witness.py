#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Differential and adversarial test suite for dbm_witness.rt."""
import argparse
from pathlib import Path
import random
import subprocess

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1

ERR_EDGE_OUT_OF_RANGE = 1
ERR_NODE_OUT_OF_RANGE = 2
ERR_BROKEN_CHAIN = 3
ERR_WEIGHT_OVERFLOW = 4
ERR_WRONG_DEST = 5
ERR_BOUND_EXCEEDED = 6
ERR_EMPTY_BOUND_EXCEEDED = 7
ERR_CYCLE_NOT_NEGATIVE = 8
ERR_CYCLE_EMPTY = 9
ERR_CYCLE_NOT_CLOSED = 10


def checked_add_i64(a, b):
    s = a + b
    if s < I64_MIN or s > I64_MAX:
        return None
    return s


def oracle_diff(edges, active_len, node_limit, src, dst, bound, witness):
    if active_len > len(edges):
        return f"ERR {ERR_EDGE_OUT_OF_RANGE} 0"
    if not witness:
        if src != dst:
            return f"ERR {ERR_WRONG_DEST} 0"
        if 0 > bound:
            return f"ERR {ERR_EMPTY_BOUND_EXCEEDED} 0"
        return "OK 0 0"
    if src >= node_limit or dst >= node_limit:
        return f"ERR {ERR_NODE_OUT_OF_RANGE} 0"
    cur = src
    total = 0
    for i, ei in enumerate(witness):
        if ei >= active_len:
            return f"ERR {ERR_EDGE_OUT_OF_RANGE} {i}"
        a, b, c = edges[ei]
        if a >= node_limit or b >= node_limit:
            return f"ERR {ERR_NODE_OUT_OF_RANGE} {i}"
        if a != cur:
            return f"ERR {ERR_BROKEN_CHAIN} {i}"
        nxt = checked_add_i64(total, c)
        if nxt is None:
            return f"ERR {ERR_WEIGHT_OVERFLOW} {i}"
        cur, total = b, nxt
    if cur != dst:
        return f"ERR {ERR_WRONG_DEST} {len(witness)}"
    if total > bound:
        return f"ERR {ERR_BOUND_EXCEEDED} {len(witness)}"
    return f"OK {total} {len(witness)}"


def oracle_cycle(edges, active_len, node_limit, witness):
    if active_len > len(edges):
        return f"ERR {ERR_EDGE_OUT_OF_RANGE} 0"
    if not witness:
        return f"ERR {ERR_CYCLE_EMPTY} 0"
    ei0 = witness[0]
    if ei0 >= active_len:
        return f"ERR {ERR_EDGE_OUT_OF_RANGE} 0"
    a0, b0, c0 = edges[ei0]
    if a0 >= node_limit or b0 >= node_limit:
        return f"ERR {ERR_NODE_OUT_OF_RANGE} 0"
    start, cur, total = a0, b0, c0
    for i, ei in enumerate(witness[1:], start=1):
        if ei >= active_len:
            return f"ERR {ERR_EDGE_OUT_OF_RANGE} {i}"
        a, b, c = edges[ei]
        if a >= node_limit or b >= node_limit:
            return f"ERR {ERR_NODE_OUT_OF_RANGE} {i}"
        if a != cur:
            return f"ERR {ERR_BROKEN_CHAIN} {i}"
        nxt = checked_add_i64(total, c)
        if nxt is None:
            return f"ERR {ERR_WEIGHT_OVERFLOW} {i}"
        cur, total = b, nxt
    if cur != start:
        return f"ERR {ERR_CYCLE_NOT_CLOSED} {len(witness)}"
    if total >= 0:
        return f"ERR {ERR_CYCLE_NOT_NEGATIVE} {len(witness)}"
    return f"OK {total} {len(witness)}"


def build_cases():
    cases = []
    def add_diff(edges, active_len, node_limit, src, dst, bound, witness):
        line = f"DIFF {active_len} {node_limit} {src} {dst} {bound} {len(edges)} {len(witness)}"
        for a, b, c in edges:
            line += f" {a} {b} {c}"
        for ei in witness:
            line += f" {ei}"
        cases.append((line, oracle_diff(edges, active_len, node_limit, src, dst, bound, witness)))

    def add_cycle(edges, active_len, node_limit, witness):
        line = f"CYCLE {active_len} {node_limit} {len(edges)} {len(witness)}"
        for a, b, c in edges:
            line += f" {a} {b} {c}"
        for ei in witness:
            line += f" {ei}"
        cases.append((line, oracle_cycle(edges, active_len, node_limit, witness)))

    # Valid path, empty reflexive (including node >= node_limit), negative bounds.
    add_diff([(0, 1, 5), (1, 2, -2)], 2, 3, 0, 2, 3, [0, 1])
    add_diff([(0, 1, 5), (1, 2, -2)], 2, 3, 0, 2, 2, [0, 1])  # bound exceeded
    add_diff([], 0, 0, 99, 99, 0, [])  # reflexive bypasses node_limit
    add_diff([], 0, 0, 99, 99, -1, [])  # empty bound exceeded
    add_diff([], 0, 0, 1, 2, 0, [])  # wrong dest
    add_diff([], 1, 0, 0, 0, 0, [])  # active_len > len(edges)
    add_diff([(0, 1, 1)], 0, 2, 0, 1, 1, [0])  # edge >= active_len
    add_diff([(0, 5, 1)], 1, 2, 0, 1, 1, [0])  # node out of range
    add_diff([(0, 1, 1), (2, 3, 1)], 2, 4, 0, 3, 10, [0, 1])  # broken chain
    add_diff([(0, 1, 1)], 1, 3, 0, 2, 10, [0])  # wrong dest at end
    # Signed overflow and underflow boundaries.
    add_diff([(0, 1, I64_MAX), (1, 2, 1)], 2, 3, 0, 2, I64_MAX, [0, 1])
    add_diff([(0, 1, I64_MIN), (1, 2, -1)], 2, 3, 0, 2, 0, [0, 1])
    add_diff([(0, 1, I64_MAX), (1, 2, I64_MIN)], 2, 3, 0, 2, -1, [0, 1])
    add_diff([(0, 1, I64_MIN), (1, 2, I64_MAX)], 2, 3, 0, 2, -1, [0, 1])
    # Negative cycles and adversarial rejections.
    add_cycle([(0, 1, 3), (1, 2, -5), (2, 0, 1)], 3, 3, [0, 1, 2])  # sum = -1
    add_cycle([(0, 1, 3), (1, 2, -4), (2, 0, 1)], 3, 3, [0, 1, 2])  # sum = 0
    add_cycle([(0, 1, 3), (1, 2, -4)], 2, 3, [0, 1])  # not closed
    add_cycle([(0, 1, -1)], 1, 2, [])  # empty cycle
    add_cycle([(0, 1, I64_MIN), (1, 0, -1)], 2, 2, [0, 1])  # cycle underflow
    add_cycle([(0, 1, I64_MAX), (1, 0, 1)], 2, 2, [0, 1])  # cycle overflow
    # Deterministic property-style random fuzz cases (seed 0).
    rng = random.Random(0)
    for _ in range(120):
        n_nodes = rng.randint(1, 6)
        n_edges = rng.randint(1, 8)
        edges = [(rng.randrange(n_nodes), rng.randrange(n_nodes),
                  rng.choice([I64_MIN, I64_MAX, -100, -1, 0, 1, 100]))
                 for _ in range(n_edges)]
        active = rng.randint(0, n_edges)
        steps = [rng.randrange(n_edges + 1) for _ in range(rng.randint(0, 5))]
        if rng.random() < 0.7:
            add_diff(edges, active, rng.randint(1, n_nodes + 1),
                     rng.randrange(n_nodes + 1), rng.randrange(n_nodes + 1),
                     rng.choice([I64_MIN, -10, 0, 10, I64_MAX]), steps)
        else:
            add_cycle(edges, active, rng.randint(1, n_nodes + 1), steps)
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    args = parser.parse_args()
    cases = build_cases()
    if args.binary is None:
        print(f"generated {len(cases)} oracle test cases (no binary supplied)")
        return
    payload = ("\n".join(line for line, _ in cases) + "\n").encode()
    expected = "".join(f"{ans}\n" for _, ans in cases).encode()
    result = subprocess.run([args.binary.resolve()], input=payload, capture_output=True, timeout=30, check=True)
    if result.stderr:
        raise ValueError(f"unexpected stderr: {result.stderr[:200]!r}")
    got_lines = result.stdout.decode().splitlines()
    exp_lines = expected.decode().splitlines()
    if len(got_lines) != len(exp_lines):
        raise ValueError(f"line count mismatch: got {len(got_lines)}, expected {len(exp_lines)}")
    for idx, (got, exp) in enumerate(zip(got_lines, exp_lines)):
        if got != exp:
            raise ValueError(f"case {idx} mismatch: got {got!r}, expected {exp!r}, input {cases[idx][0]!r}")
    print(f"all {len(cases)} dbm_witness differential and adversarial cases passed")


if __name__ == "__main__":
    main()
