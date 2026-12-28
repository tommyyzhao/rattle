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


def oracle(folder):
    with (folder / "routes.txt").open(encoding="utf-8-sig", newline="") as src:
        routes = {}
        for row in csv.DictReader(src, strict=True):
            key = row["route_id"]
            if not key or key in routes:
                raise ValueError("bad route")
            routes[key] = row["route_short_name"]
    with (folder / "trips.txt").open(encoding="utf-8-sig", newline="") as src:
        counts = Counter((row["route_id"], row["service_id"]) for row in csv.DictReader(src, strict=True))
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
        ]:
            write(folder, r, t)
            check(exe, folder)
        generate(folder, 350, 25000)
        check(exe, folder)
        for r, t in [
            (b"", trips), (routes, b""), (routes + b"A,2\n", trips),
            (routes, trips + b"B,WK\n"), (routes, trips + b"A\n"),
            (routes, trips + b'A,W"K\n'), (routes, trips + b'A,"WK'),
            (routes, trips + b'A,"WK"x\n'), (routes, trips + b"A,WK\r"),
            (routes, b"route_id,service_id,service_id\nA,X,Y\n"),
            (routes, b"route_id,trip_id\nA,X\n"), (routes, trips + b"A,\xff\n"),
            (routes, trips + b"A,\n"), (routes + b",name\n", trips),
        ]:
            write(folder, r, t)
            check(exe, folder, valid=False)
        (folder / "routes.txt").unlink()
        check(exe, folder, valid=False)
    for feed in feeds:
        check(exe, Path(feed))
    print(f"Usage, valid and invalid fixtures, 25k trips and {len(feeds)} external feeds passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2:])
