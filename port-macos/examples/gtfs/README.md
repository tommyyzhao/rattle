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
