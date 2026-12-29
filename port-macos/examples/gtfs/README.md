# Count scheduled trips by route and service

This plain Rattle example joins two files from a GTFS schedule. It counts rows in
`trips.txt`, looks up the short name in `routes.txt`, and writes one CSV row per
route and service, ordered by the UTF-8 bytes of those two IDs. It does not expand
calendar dates or frequency rules. Routes without trips have no output row.

From `port-macos` with the native compiler built, run

```sh
./compile.sh examples/gtfs/gtfs_join.rt build/gtfs_join
python3 examples/gtfs/test_gtfs.py build/gtfs_join
build/gtfs_join /path/to/routes.txt /path/to/trips.txt > totals.csv
```

To check an actual schedule against Python's CSV parser, append the directory
containing both text files to the test command. The test accepts several such
directories. It does not fetch data. Two small inputs used during development
were the [GTFS example feed](https://developers.google.com/static/transit/gtfs/examples/sample-feed.zip)
and the [Compagnie des Autobus de Monaco schedule](https://www.data.gouv.fr/datasets/gtfs-3).

The Python reference checks required columns and rejects bare quotes and lone
CR record endings that Python's CSV reader can otherwise accept. The test
requires both implementations to reject malformed fixtures. Valid cases
include embedded line breaks, escaped quotes and a 150,000-byte field.

## Input and output

- Supply UTF-8 CSV with an optional initial BOM, a header and LF or CRLF record
  ends. The last record may end at EOF. Quoted fields can contain line breaks,
  commas and doubled quotes. Bare quotes in unquoted fields are rejected.
- Routes require `route_id` and `route_short_name`. Trips require `route_id` and
  `service_id`. The columns may appear in any order. Short names may be empty.
  The program requires nonempty IDs, unique route definitions and known routes
  for all trips. It checks only the columns needed for this join.
- The output header is `route_id,service_id,route_short_name,count`. Output uses
  CRLF. Exit status 2 indicates incorrect usage and 1 indicates a data or I/O error.

The program loads the routes, then reads trips through a 64 KiB buffer. If a
record crosses a buffer boundary, it retries the record before counting it.
The buffer grows to accommodate unusually long records. Memory also depends
on the route index, distinct route and service pairs, and reused field buffers.
All input is checked before results are emitted. This is an execution-tested
example. There is no formal proof or full GTFS validation.

## Routes sharing a stop

`transfers.rt` answers a batch of two-hop graph queries. It lists every
other route that shares at least one stop with the requested route.
This is a connectivity query. It ignores dates, direction, walking
transfers, departure times and pickup restrictions.

From `port-macos`, use a native compiler to build and check the program.

```sh
./compile.sh examples/gtfs/transfers.rt build/transfers
printf 'E A park\nE B park\nE C park\nQ B\nQ missing\n' | build/transfers
python3 examples/gtfs/test_transfers.py build/transfers
```

The first query prints `A C`. The second prints a blank line. Use one
UTF-8 record per line, all `E route stop` records before any `Q route`
records. End records with LF or CRLF. The final newline is optional.
Spaces, tabs, form feeds and carriage returns separate fields. Blank lines
are ignored. Identifiers are case-sensitive. Nonbreaking spaces and
vertical tabs are part of an identifier, including in the Python feed
projection. Each result contains space-separated route IDs in UTF-8 byte
order without duplicates.
Unknown routes and routes without neighbors produce empty lines.
Malformed records fail before any output. The program reads the entire
batch into memory.

The program looks at the last few records to choose a plan. For up to
eight queries it stores route-stop pairs and scans them. For inputs
smaller than 4 GiB, each pair uses four 32-bit byte offsets into the
input. Larger inputs use full string slices so offsets cannot wrap.
Batches with more than eight queries group numeric stop IDs by route
while parsing, so the index needs no
separate copy of the edge list. Sorting routes before building the reverse
index gives them numbers in output order.
The cutoff is a heuristic. Force either plan with `--scan` or `--index`
to compare their costs on the same input.

The test compares both plans with Python set intersections and an
in-memory SQLite join. To check an extracted GTFS schedule, append its
directory to the test command. The test joins `trips.txt` to
`stop_times.txt`, drops duplicate route-stop pairs and queries each
route served. To run just the graph query on this projection, use

```sh
python3 examples/gtfs/test_transfers.py --emit /path/to/feed > build/routes.graph
build/transfers < build/routes.graph
```
