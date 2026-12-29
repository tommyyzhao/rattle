# SPDX-License-Identifier: Apache-2.0
"""Bind successful check-o3 shards to the same program list and local build."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import unicodedata

from program_outcome import TRAPS


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            sha.update(chunk)
    return sha.hexdigest()


def source_snapshot(checkout, tree, tests):
    """Hash the logical source trees, following checkout-local links on a stable checkout."""
    # Do not reuse a digest across the before/after scans, even with identical timestamps.
    memo, active = {}, set()

    def node(*parts):
        return hashlib.sha256(canonical(parts)).hexdigest()

    def locate(path):
        # Preserve the last component so that a link to another link binds both.
        # Never simplify ".." across a directory symlink.
        parts = path.relative_to(checkout).parts
        current = checkout
        for index, part in enumerate(parts):
            if part == "..":
                if current == checkout:
                    raise ValueError(f"source link leaves checkout: {path}")
                current = current.parent
            else:
                current /= part
                if index + 1 < len(parts) and not stat.S_ISDIR(current.lstat().st_mode):
                    raise ValueError(f"expected a real source directory: {current}")
        return current

    def visit(path):
        if path in active:
            raise ValueError(f"source link cycle at {path}")
        if path in memo:
            return memo[path]
        active.add(path)
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            raw = os.readlink(path)
            raw.encode("utf-8")
            target = Path(raw)
            if target.is_absolute():
                label = ["checkout", target.relative_to(checkout).as_posix()]
            else:
                label = ["relative", raw]
                target = path.parent / target
            destination = locate(target)
            if path.is_relative_to(destination):
                raise ValueError(f"source link cycle at {path}")
            referent, directory = visit(destination)
            # Confirm the OS can also traverse this chain, including a
            # trailing slash or a platform-specific symlink depth limit.
            path.stat()
            result = node("link", label, referent), directory
        elif stat.S_ISDIR(mode):
            children, seen = [], set()
            for child in sorted(path.iterdir()):
                child.name.encode("utf-8")
                key = unicodedata.normalize("NFC", child.name).casefold()
                if key in seen:
                    raise ValueError(f"ambiguous source names in {path}")
                seen.add(key)
                children.append([child.name, visit(child)[0]])
            result = node("directory", children), True
        elif stat.S_ISREG(mode):
            result = node("file", digest(path)), False
        else:
            raise ValueError(f"unsupported source entry: {path}")
        active.remove(path)
        memo[path] = result
        return result

    roots = {"tests": Path(tests), "library": tree / "library", "logic": tree / "logic",
             "generated": tree / "build", "third_party": checkout / "rattle/third_party"}
    hashes = {}
    for role, root in roots.items():
        value, directory = visit(locate(root))
        if not directory:
            raise ValueError(f"expected a directory for {role}: {root}")
        hashes[role] = value
    if not Path(tests).samefile(checkout / "rattle/tests"):
        raise ValueError("test discovery and build use different directories")
    return {"schema": "rattle.source-tree.v1", "sha256": hashes}


def plan(port, tests, roots, want, count, *, source_tree=False):
    if not 1 <= count <= len(roots):
        raise ValueError("every shard must contain at least one program")
    programs = {Path(root).relative_to(tests).as_posix(): digest(Path(root)) for root in roots}
    if len(programs) != len(roots):
        raise ValueError("duplicate test program")
    files = ["check-o3.py", "o3_shards.py", "program_outcome.py", "edge_outcome.py",
             "differ_run.py", "signal_test.py", "compile.sh", "stdlib-cache.py",
             "build/rattle-a64"]
    for crate in ("core", "os", "access", "global", "alloc", "heap", "std"):
        files.extend(f"build/std/{crate}.{ext}" for ext in ("rti", "rtc", "rtb", "rtg", "rto"))
    tools = {name: digest(port / name) for name in files}
    checker = (port / "build/rattle-a64").resolve().with_name("libantt_link.dylib")
    if checker.exists():
        tools[checker.name] = digest(checker)
    if "programs/linux/signals/src/main.rt" in programs:
        tools["signals/output"] = digest(Path(tests) / "programs/linux/signals/output")
    for program in programs:
        fixture = TRAPS.get(program)
        if fixture:
            tools["tests/" + fixture] = digest(Path(tests) / fixture)
    revision = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=port, text=True).strip()
    result = {"schema": "rattle.check-o3.v1", "revision": revision, "filter": want, "shards": count,
              "tools": tools, "programs": programs}
    if source_tree:
        result.update(schema="rattle.check-o3.v2",
                      sources=source_snapshot(port.parent, port / "build/arm64/rattle", tests))
    return result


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
