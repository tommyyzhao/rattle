# Workflow replay

This example computes the next command for a three-step workflow in plain Rattle. The activities are ingesting a dataset, aggregating records and compressing the result. Replay never runs an activity. A caller can reconstruct the next command after a restart by reading the recorded results from the beginning.

From `port-macos` with the native compiler built, run

```sh
./compile.sh examples/replay/replay.rt build/replay
printf '\nS1F2\nS1F2T3\nS1F2T3S3S4\nS1S1\n' | build/replay
python3 examples/replay/test_replay.py build/replay
```

The five lines print

```text
run ingest 1
wait 3
run aggregate 3
completed
invalid
```

Each input line is one independent history. An empty line starts a workflow. Each event consists of one uppercase ASCII letter followed by its single-digit attempt ID. There are no separators. Use LF between histories. The last nonempty history can end at EOF.

| Event | Meaning |
|---|---|
| S | The current attempt succeeded. Advance to the next step or complete. |
| F | The current attempt failed. Wait for a retry timer, or fail after three attempts on this step. |
| T | The recorded timer for the next attempt fired. Run that attempt. |
| C | Cancel the running or waiting attempt. |

IDs start at 1 and increase across the workflow, including retries. A timer and the run it releases share an ID. Three steps with three attempts each use IDs 1 through 9. A malformed event, stale ID, duplicate completion or event after a terminal outcome invalidates the history. Replaying the same valid prefix always gives the same command. The caller must keep effects idempotent, using a workflow identifier together with the attempt ID.

Replay batches complete replies up to a 4 KiB threshold and writes any
remaining replies before reading more input. A caller can send a line and
wait for its reply while keeping stdin open. An unfinished line waits for
LF or EOF.

The Python test generates all valid prefixes from the grammar and checks
extensions, truncated events, input across read boundaries and replies on
an open pipe. This is an execution test for the native port. There is no
checked theorem, task executor or Temporal protocol support here.

## Restart from a local journal

The companion program keeps one history in a regular file. Run these commands
from `port-macos` with a fresh path. Each invocation starts a new process.

```sh
./compile.sh examples/replay/journal.rt build/journal
python3 examples/replay/test_journal.py build/journal
dir=$(mktemp -d)
build/journal "$dir/events" S1
build/journal "$dir/events" F2
build/journal "$dir/events"
build/journal "$dir/events" T3
```

The first success prints `run aggregate 2`. Failure and the subsequent
read both print `wait 3`. The timer prints `run aggregate 3`.
A missing file reads as an empty history. Supply exactly one event to
append. A duplicate, a stale attempt or a transition after a terminal
outcome fails without changing the history. Exit status 2 indicates usage
and 1 indicates a rejected event, damaged journal or I/O error.

Each record is nine bytes. The first five bytes are ASCII `R`, version
byte 1, the zero-based record number, the event letter and the ASCII
attempt digit. The last four are the little-endian CRC-32 of those five
bytes. Three steps with two retries each permit at most 15 events, or
135 bytes. A short final record is ignored only if every available byte
matches a possible next record. Reading leaves it in place. The next
valid append trims that fragment and syncs the file before writing.

The journal uses shared locks for readers and exclusive locks for writers.
All participants must cooperate and keep the same file in place. A writer
holds the lock from before replay through `write_all` and `sync_all`.
After a failed write or a lost response, read the file before retrying.
Check the prior history, record position and exact event. A timer and the
next activity can share an attempt digit, as in `F1T2S2`. Never change an
attempt digit to make a stale retry succeed.
The CRC detects accidental damage. A lost suffix of complete records
looks like an earlier history. The program does not sync the parent
directory on creation or guarantee survival of a power loss.

The test compares the binary format with Python's CRC-32, reconstructs
every valid history, cuts a longest history at every byte and checks
recovery and repair. It flips every bit at every cut of a second record.
Changing an S to a C before any checksum byte arrives can leave a valid
partial record. The test checks all 1,040 distinct valid torn histories
and rejects trailing bytes after each terminal outcome. For every legal
append it replaces a different torn event, retries from every incomplete
byte image of that replacement and checks that a full write followed by a
duplicate leaves the file unchanged. These are restart tests on prepared
files. They do not simulate storage failures. The test also races two
writers creating the same file and checks conflicting writers behind a
held lock on both an empty journal and a torn first record.

## Restart the transit pipeline

From `port-macos`, run `THREADS=2 python3 examples/replay/test_pipeline.py`
with a built native compiler and the full checkout. This builds the
workers in a temporary directory with each code generator.

To repeat the clean run and all nine restart cases on a small GTFS
schedule, append one or more directories containing `routes.txt` and
`trips.txt`. The test copies the input into temporary directories and
leaves the supplied files alone. Each uncompressed `trips.txt` must fit
in 1 MiB. The failure cases still use the built-in fixture.

The test unpacks a trips feed, joins it with route names using
`gtfs_join`, then compresses the totals. The small `codec.rt` worker
uses the repository's Rust-dialect `stack/compress` library compiled by
Rattle. It reads a fixture into memory and limits decompression to 1 MiB.

Python coordinates the test and checks the results against its CSV and
gzip libraries. Each worker writes a staging file. Before replacing the
destination, the test checks the staged data and requires empty stderr.
The codec successfully decodes two deliberately incorrect feeds. One
is a byte short and the other has an extra byte in a second gzip member.
The test rejects both, preserves the previous result and retries. A
correct feed split across two members must pass. A substitute worker
that emits the right bytes but writes to stderr must also fail.

The test repeats a step after staging and after atomic replacement,
before appending its success. After recording success it checks that
repeating the event leaves the journal unchanged.

The reference join uses private copies of the original route and trip
bytes. Before publishing a retry, the coordinator compares the staged
bytes with any result it already published for that attempt. It checks
the routes and previously committed outputs before replacement and
checks them again with the new output before acknowledging success.
Two tests edit a route name without changing the file length or timestamp,
once after ingest and once after a directory sync error. Both leave the
journal at the aggregate step and preserve any prior result.

A bad gzip checksum, a missing trailer and an unknown route must each
leave an existing result intact. The test records failure, repairs the
input and records a timer event before retrying. If a directory blocks
publication after the worker succeeds, the journal must still request
the same attempt. The test removes the obstruction and retries without
advancing the attempt number.

The coordinator syncs the staged file before replacement and the parent
directory after it. The test injects errors at each sync, with and without
an existing result. A file sync error leaves the old name unchanged. After
a directory sync error, new readers see the replacement but its durability
is unknown. A reader holding the old file still sees the old bytes. In
both cases the journal stays on the same attempt until a successful retry.

Each read of the journal and each replay starts a new process. This tests interruptions
between operations with one coordinator. It does not simulate power loss
or competing workers publishing the same file. The coordinator keeps its
reference bytes in memory. The journal alone cannot recover the identity
of those inputs after a coordinator crash.
