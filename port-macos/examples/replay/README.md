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

The Python test generates all valid prefixes from the grammar and checks extensions, truncated events and input across read boundaries. This is an execution test for the native port. There is no checked theorem, durable store, task executor or Temporal protocol support here.
