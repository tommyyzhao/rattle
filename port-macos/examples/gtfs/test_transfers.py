# SPDX-License-Identifier: Apache-2.0
"""Compare both Rattle implementations with set intersection and a SQLite join."""
import csv
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile


def batch(edges, queries):
    data = "".join(f"E {r} {s}\n" for r, s in edges) + "".join(f"Q {r}\n" for r in queries)
    return data.encode()


def oracle(edges, queries):
    stops = {}
    for route, stop in edges:
        stops.setdefault(route, set()).add(stop)
    lines = []
    for start in queries:
        wanted = stops.get(start, set())
        lines.append(" ".join(sorted(r for r, other in stops.items() if r != start and wanted & other)))
    return "".join(line + "\n" for line in lines).encode()


def sql(edges, queries):
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE edges(route TEXT, stop TEXT, PRIMARY KEY(route, stop)) WITHOUT ROWID")
        db.executemany("INSERT OR IGNORE INTO edges VALUES (?, ?)", edges)
        db.execute("CREATE INDEX routes ON edges(stop, route)")
        select = """SELECT DISTINCT b.route FROM edges a JOIN edges b ON a.stop = b.stop
                    WHERE a.route = ? AND a.route != b.route ORDER BY b.route"""
        return "".join(" ".join(r for r, in db.execute(select, (q,))) + "\n" for q in queries).encode()
    finally:
        db.close()


def feed(folder):
    # Project the full schedule, ignoring service dates and direction.
    with (folder / "trips.txt").open(encoding="utf-8-sig", newline="") as f:
        trips = {row["trip_id"]: row["route_id"] for row in csv.DictReader(f)}
    with (folder / "stop_times.txt").open(encoding="utf-8-sig", newline="") as f:
        edges = {(trips[row["trip_id"]], row["stop_id"]) for row in csv.DictReader(f)}
    if any(not key or any(c in " \t\r\n\f" for c in key) for pair in edges for key in pair):
        raise ValueError("feed needs nonempty identifiers without record or field separators")
    return sorted(edges), sorted({r for r, _ in edges})


def synthetic(seed):
    rng = random.Random(seed)
    routes = [f"R{i}" for i in range(200)]
    edges = [(r, f"S{rng.randrange(500)}") for r in routes for _ in range(12)]
    edges.extend((r, "central") for r in routes[::3])
    edges.extend(edges[:100])
    rng.shuffle(edges)
    return edges, [rng.choice(routes) for _ in range(500)]


def check_cutoff(exe):
    # split_ascii_whitespace keeps vertical tabs and nonbreaking spaces in identifiers.
    routes = ["A", "B", "r\u00a0x", "r\vx", "é"]
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "trips.txt").write_text("route_id,trip_id\n" + "".join(
            f"{route},{i}\n" for i, route in enumerate(routes)), encoding="utf-8")
        (root / "stop_times.txt").write_text(
            "trip_id,stop_id\n0,hub\n1,hub\n1,hub\n0,東\n2,東\n3,東\n4,東\n", encoding="utf-8")
        pairs, names = feed(root)
    assert names == sorted(routes)
    queries = ["A", "B", "missing", "r\u00a0x", "A", "r\vx", "é", "B", "A"]
    expected = oracle(pairs, queries)
    assert expected == sql(pairs, queries)
    assert expected.startswith("B r\vx r\u00a0x é\nA\n\n".encode())
    for order in (pairs, pairs[::-1]):
        for n in (8, 9):
            data = batch(order * 2, queries[:n]).replace(b" ", b"\t").replace(b"\n", b"\r\n")
            want = oracle(pairs, queries[:n])
            assert expected.startswith(want)
            for flags in ([], ["--scan"], ["--index"]):
                for raw in (data.rstrip(b"\r\n"), data + b" \t\r\n"):
                    result = subprocess.run([exe, *flags], input=raw, capture_output=True, timeout=10, check=True)
                    assert result.stdout == want and not result.stderr, (n, flags, result)
                for suffix in (b"Q A extra", b"E late hub", b"Q \xff"):
                    result = subprocess.run([exe, *flags], input=data + suffix, capture_output=True, timeout=10)
                    assert result.returncode == 1 and not result.stdout, (n, flags, suffix, result)


def check(exe, feeds):
    check_cutoff(exe)
    edges = [("A", "東"), ("A", "東"), ("B", "東"), ("Z", "南"), ("C,1", "東"),
             ("métro", "東"), ("métro", "駅"), ("A", "駅"), ("終", "東")]
    long_id = "駅" * 24000
    cases = [([], []), ([], ["missing"]), (edges, ["終"]), (edges, ["C,1"]),
             ([(long_id, "東"), ("A", "東"), ("A", long_id), ("B", long_id)], ["A"]),
             (edges, ["A", "Z", "missing", "métro", "A"]),
             ([(f"R{i}", "hub") for i in range(100)], ["R5", "R0"]), synthetic(2026016), *feeds]
    # Exercise both sides of the plan cutoff with duplicate edges and
    # repeated queries that must not inherit marks from an earlier result.
    for n in (8, 9):
        cases.append((edges * 64, (["A", "missing", "métro"] * 3)[:n]))
    for pairs, queries in cases:
        expected = oracle(pairs, queries)
        assert expected == sql(pairs, queries)
        data = batch(pairs, queries)
        for flags in ([], ["--scan"], ["--index"]):
            for raw in (data, b"\n" + data.rstrip(b"\n").replace(b" ", b"\t").replace(b"\n", b"\r\n"),
                        data.replace(b" ", b"\f"),
                        data.replace(b"\n", b"\n \t\n")):
                result = subprocess.run([exe, *flags], input=raw, capture_output=True, timeout=20, check=True)
                assert result.stdout == expected and not result.stderr, (flags, result.stdout[:100])
    for bad in (b"E A", b"Q", b"Q A B", b"X A", b"Q A\nE A S", b"Q A\nQ \xff", b"E A S extra",
                b"E A S\nE B S\nQ A\nQ B extra", b"E bad\n" + b"Q A\n" * 9, b"Q A\n" * 9 + b"E B C\n"):
        for flags in ([], ["--scan"], ["--index"]):
            result = subprocess.run([exe, *flags], input=bad, capture_output=True, timeout=10)
            assert result.returncode == 1 and not result.stdout, (bad, result)
    for flags in (["--bad"], [b"\xff"], ["--scan", "--index"]):
        result = subprocess.run([exe, *flags], input=b"Q A\n", capture_output=True, timeout=10)
        assert result.returncode == 2 and not result.stdout and result.stderr, result
    print(f"{len(cases)} batches, four layouts, automatic and forced plans, UTF-8 cutoff and invalid inputs passed")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--emit":
        sys.stdout.buffer.write(batch(*feed(Path(sys.argv[2]))))
    elif len(sys.argv) >= 2 and sys.argv[1] != "--emit":
        if not __debug__:
            sys.exit("Run this test with Python assertions enabled")
        check(Path(sys.argv[1]).resolve(), [feed(Path(folder)) for folder in sys.argv[2:]])
    else:
        sys.exit("usage: test_transfers.py EXE [FEED ...] | --emit FEED")
