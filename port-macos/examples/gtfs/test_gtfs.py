# SPDX-License-Identifier: Apache-2.0
"""Check a native gtfs_join executable with generated cases and optional feed folders."""
from collections import Counter
from pathlib import Path
import csv
import io
import random
import subprocess
import sys
import tempfile


def encode(rows):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows(rows)
    return stream.getvalue().encode()


def checked_lines(src):
    # Even in strict mode csv.reader accepts bare quotes and lone CR
    # terminators. A doubled quote toggles twice inside a quoted field.
    quoted = False
    for line in src:
        for i, char in enumerate(line):
            if char == '"':
                if not quoted and i and line[i - 1] not in ',"':
                    raise ValueError("quote in unquoted field")
                quoted = not quoted
        if not quoted and line.endswith("\r"):
            raise ValueError("expected LF after CR")
        yield line


def fields(path, second):
    with path.open(encoding="utf-8-sig", newline="") as src:
        rows = csv.reader(checked_lines(src), strict=True)
        header = next(rows, [])
        if header.count("route_id") != 1 or header.count(second) != 1:
            raise ValueError("missing or duplicate required column")
        i, j = header.index("route_id"), header.index(second)
        for row in rows:
            if len(row) <= max(i, j) or not row[i]:
                raise ValueError("missing field or empty route ID")
            yield row[i], row[j]


def oracle(folder):
    # Python's default field limit is smaller than a valid multi-buffer
    # record. Bound it by the fixture size and restore it even on rejection.
    limit = csv.field_size_limit()
    try:
        csv.field_size_limit(max(limit, (folder / "routes.txt").stat().st_size,
                                 (folder / "trips.txt").stat().st_size))
        return join(folder)
    finally:
        csv.field_size_limit(limit)


def join(folder):
    routes = {}
    for key, name in fields(folder / "routes.txt", "route_short_name"):
        if key in routes:
            raise ValueError("duplicate route")
        routes[key] = name
    counts = Counter()
    for route, service in fields(folder / "trips.txt", "service_id"):
        if route not in routes or not service:
            raise ValueError("unknown route or empty service")
        counts[route, service] += 1
    output = [["route_id", "service_id", "route_short_name", "count"]]
    for (route, service), count in sorted(counts.items()):
        output.append([route, service, routes[route], count])
    return encode(output)


def check(exe, folder, valid=True):
    result = subprocess.run([exe, folder / "routes.txt", folder / "trips.txt"],
                            capture_output=True, timeout=30)
    if valid:
        assert result.returncode == 0, result.stderr
        assert result.stdout == oracle(folder), folder
    else:
        assert result.returncode == 1 and result.stderr and not result.stdout, result
        try:
            oracle(folder)
        except (ValueError, csv.Error):
            pass
        else:
            raise AssertionError("reference accepted a malformed feed")


def write(folder, routes, trips):
    (folder / "routes.txt").write_bytes(routes)
    (folder / "trips.txt").write_bytes(trips)


def generate(folder, n, size):
    rng = random.Random(730)
    ids = [f"R{i}" for i in range(n)]
    rng.shuffle(ids)
    routes = [["route_short_name", "agency_id", "route_id"]]
    routes.extend([[f'Line "{key}", 東', "agency", key] for key in ids])
    trips = [["service_id", "trip_id", "route_id"]]
    trips.extend([[str(rng.randrange(7)), str(i), rng.choice(ids)] for i in range(size)])
    write(folder, encode(routes), encode(trips))


def boundaries(exe, folder, routes):
    # Put the first byte of each sequence at the end of the first read.
    header = b"route_id,service_id,extra\r\n"
    start = header + b'A,WK,"'
    prefix = start + b"x" * (65535 - len(start))
    for tail in [b'""y"\r\n', b'\r\ny"\n', b'\xf0\x9f\x9a\x8c"', b'"']:
        write(folder, routes, prefix + tail)
        check(exe, folder)
    for tail in [b'\xc0\x80"', b'\xed\xa0\x80"', b'\xf0\x9f', b'"x', b'""']:
        write(folder, routes, prefix + tail)
        check(exe, folder, valid=False)

    row = header + b"A,WK,"
    # Bare quotes are invalid even in a column the join does not use.
    # Exercise both sides of a read boundary and a late failure after a
    # buffer of valid rows. Python's csv.reader accepts these bare quotes.
    for offset in (65535, 65536):
        write(folder, routes, row + b"x" * (offset - len(row)) + b'"bad\n')
        check(exe, folder, valid=False)
    write(folder, routes, header + b"A,WK,ok\n" * 9000 + b'A,WK,b"ad')
    check(exe, folder, valid=False)

    for suffix in [b"\r\nA,WK,next", b"\nA,WK,next\n", b"xx\nA,WK,last"]:
        write(folder, routes, row + b"x" * (65535 - len(row)) + suffix)
        check(exe, folder)
    # A header spanning multiple reads and an ID that starts with a literal BOM.
    wide = b"\xef\xbb\xbfroute_id," + b"x" * 75000 + b",service_id\n"
    write(folder, routes, wide + b"A,,WK\nA,,\xef\xbb\xbfWK\n")
    check(exe, folder)
    write(folder, routes, start + b"x" * 150000 + b'""end"\r\n')
    check(exe, folder)
    # A BOM at the start of a retried row is data, even at byte zero of the buffer.
    write(folder, routes, row + b"x" * (65532 - len(row)) + b"\n\xef\xbb\xbfA,WK,last")
    check(exe, folder, valid=False)
    for tail in [b"\r", b"\nA", b"\nA,,X", b"\nA,WK,\xff"]:
        write(folder, routes, row + b"x" * (65535 - len(row)) + tail)
        check(exe, folder, valid=False)


def main(exe, feeds):
    assert subprocess.run([exe], capture_output=True).returncode == 2
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        routes = b"route_id,route_short_name\nA,1\n"
        trips = b"route_id,service_id\nA,WK\n"
        for r, t in [
            (routes, trips),
            (routes, b"route_id,service_id\n"),
            (b'\xef\xbb\xbfroute_short_name,route_id\r\n"City, ""line""\r\n2",Z\r\n,\xc3\xa9',
             b'\xef\xbb\xbfservice_id,route_id\nX,\xc3\xa9\n"X,Y",Z\nX,\xc3\xa9'),
            (b"route_id,route_short_name\nA,", b"service_id,route_id\r\nWK,A"),
            (b'route_id,route_short_name\nA,"a\rb""c"\n',
             b'route_id,service_id,optional\nA,"X\r\nY"\nA,"X""Y",extra,unused\n'),
        ]:
            write(folder, r, t)
            check(exe, folder)
        boundaries(exe, folder, routes)
        generate(folder, 350, 25000)
        check(exe, folder)
        # A valid join must still fail if stdout is a read-only descriptor.
        with (folder / "routes.txt").open("rb") as readonly:
            failed = subprocess.run([exe, folder / "routes.txt", folder / "trips.txt"],
                                    stdout=readonly, stderr=subprocess.PIPE, timeout=30)
        assert failed.returncode == 1 and failed.stderr == b"gtfs_join: cannot write output\n", failed
        for r, t in [
            (b"", trips), (routes, b""), (routes + b"A,2\n", trips),
            (routes, trips + b"B,WK\n"), (routes, trips + b"A\n"),
            (routes, trips + b'A,W"K\n'), (routes, trips + b'A,"WK'),
            (routes, trips + b'A,"WK"x\n'), (routes, trips + b"A,WK\r"),
            (routes, b"route_id,service_id,service_id\nA,X,Y\n"),
            (routes, b"route_id,trip_id\nA,X\n"), (routes, trips + b"A,\xff\n"),
            (routes, trips + b"A,\n"), (routes + b",name\n", trips),
            (routes, trips + b"\n"), (routes, trips + b",WK\n"),
            (b"route_id,route_short_name\nA\n", trips),
            (b"route_id,route_id,route_short_name\nA,A,1\n", trips),
            (b"route_id,route_short_name,route_short_name\nA,1,2\n", trips),
            (routes, b"route_id,service_id,service_id\n"),
        ]:
            write(folder, r, t)
            check(exe, folder, valid=False)
        (folder / "routes.txt").unlink()
        missing = subprocess.run([exe, folder / "routes.txt", folder / "trips.txt"],
                                 capture_output=True, timeout=30)
        assert missing.returncode == 1 and not missing.stdout, missing
        assert missing.stderr == b"gtfs_join: cannot read routes\n", missing
    for feed in feeds:
        check(exe, Path(feed))
    print(f"Usage, valid and invalid fixtures, 25k trips and {len(feeds)} external feeds passed")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    main(Path(sys.argv[1]).resolve(), sys.argv[2:])
