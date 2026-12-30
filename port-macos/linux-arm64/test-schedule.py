#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check independent compiler scheduling and deterministic link order."""
from collections import Counter
from pathlib import Path
import threading
from unittest.mock import patch

import bootstrap


def main():
    graph = {"base": [], "a": ["base"], "b": ["base"], "end": ["a", "b"]}
    barrier = threading.Barrier(2, timeout=10)
    completed = set()

    def build(name):
        if not set(graph[name]) <= completed:
            raise AssertionError(f"early start for {name}")
        if name in ("a", "b"):
            barrier.wait()
        completed.add(name)

    bootstrap.schedule(graph, build, 2)
    if completed != set(graph):
        raise AssertionError("missing outputs")
    attempted = []

    def fail(name):
        attempted.append(name)
        if name == "a":
            raise RuntimeError("compile failed")

    try:
        bootstrap.schedule(graph, fail, 2)
    except RuntimeError as error:
        if str(error) != "compile failed" or "end" in attempted:
            raise
    else:
        raise AssertionError("lost build failure")

    def order(jobs):
        invocations = []
        def record(*args, **kwargs):
            name = args[args.index("--crate-name") + 1]
            truncate = name in {"x64_encode", "vector", "simplify"}
            if truncate != ("--lossy-casts" in args):
                raise AssertionError(f"wrong cast mode for {name}")
            if truncate and args[args.index("--lossy-casts") + 1] != name:
                raise AssertionError("cast option names a different crate")
            invocations.append(name)

        with patch.object(bootstrap, "run", record):
            files = bootstrap.build_crates("compiler", Path("out"), native=True, bundle=True,
                                           cli=True, jobs=jobs)
        if Counter(invocations) != Counter(path.stem for path in files):
            raise AssertionError("output list does not match build")
        if len(set(files)) != len(files):
            raise AssertionError("duplicate compilation")
        return files

    serial = order(1)
    if serial != order(3) or serial[-1].stem != "rattle":
        raise AssertionError("different link order")
    print(f"{len(serial)} crates, identical link order, dependency and failure checks passed")


if __name__ == "__main__":
    main()
