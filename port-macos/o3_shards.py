# SPDX-License-Identifier: Apache-2.0
"""Bind successful check-o3 shards to the same program list and local build."""
import hashlib
import json
from pathlib import Path
import subprocess


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            sha.update(chunk)
    return sha.hexdigest()


def plan(port, tests, roots, want, count):
    if not 1 <= count <= len(roots):
        raise ValueError("every shard must contain at least one program")
    programs = {Path(root).relative_to(tests).as_posix(): digest(Path(root)) for root in roots}
    if len(programs) != len(roots):
        raise ValueError("duplicate test program")
    files = ["check-o3.py", "o3_shards.py", "signal_test.py", "compile.sh", "stdlib-cache.py",
             "build/rattle-a64"]
    for crate in ("core", "os", "access", "global", "alloc", "heap", "std"):
        files.extend(f"build/std/{crate}.{ext}" for ext in ("rti", "rtc", "rtb", "rtg", "rto"))
    tools = {name: digest(port / name) for name in files}
    checker = (port / "build/rattle-a64").resolve().with_name("libantt_link.dylib")
    if checker.exists():
        tools[checker.name] = digest(checker)
    if "programs/linux/signals/src/main.rt" in programs:
        tools["signals/output"] = digest(Path(tests) / "programs/linux/signals/output")
    revision = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=port, text=True).strip()
    return {"schema": "rattle.check-o3.v1", "revision": revision, "filter": want, "shards": count,
            "tools": tools, "programs": programs}


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def assigned(run, index):
    if not 0 <= index < run["shards"]:
        raise ValueError("invalid shard index")
    return sorted(run["programs"])[index::run["shards"]]


def receipt(run, index, results):
    if results != [(name, "same") for name in assigned(run, index)]:
        raise ValueError(f"incomplete or unsuccessful shard {index}")
    return canonical({"schema": run["schema"], "revision": run["revision"], "shard": index,
                      "shards": run["shards"], "plan_sha256": hashlib.sha256(canonical(run)).hexdigest(),
                      "results": results})


def record(folder, run, index, results):
    data = receipt(run, index, results)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{index}.json").open("xb") as output:
        output.write(data)


def verify(folder, run):
    expected = {f"{i}.json" for i in range(run["shards"])}
    if {path.name for path in folder.iterdir()} != expected:
        raise ValueError("expected exactly one receipt per shard")
    for i in range(run["shards"]):
        wanted = receipt(run, i, [(name, "same") for name in assigned(run, i)])
        if (folder / f"{i}.json").read_bytes() != wanted:
            raise ValueError(f"shard {i} differs from the expected results or build")
