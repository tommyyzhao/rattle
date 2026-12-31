#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check independent compiler scheduling and deterministic link order."""
from collections import Counter
from pathlib import Path
import runpy
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
from unittest.mock import patch

import bootstrap


def test_compiler_objects(serial, jobs, targets):
    manifest = bootstrap.crates()
    library = set(bootstrap.LIBRARY.split(","))

    def closure(names):
        needed = set(names)
        todo = list(names)
        while todo:
            for dep in manifest[todo.pop()][1]:
                if dep not in needed:
                    needed.add(dep)
                    todo.append(dep)
        return needed

    selected = closure(targets)
    with TemporaryDirectory() as directory:
        stage = Path(directory)
        original = [stage / p.name for p in serial if p.stem != "front"]
        support = stage / "support"
        bodies = {name: stage / "mir" / f"{name}.rtb" for name in library}
        optimized = set()
        barrier = threading.Barrier(2, timeout=10)

        def record(seed, mode, *args, **kwargs):
            name = args[args.index("--crate-name") + 1]
            index = args.index("--output") + 1
            if name not in selected or name in optimized:
                raise AssertionError(f"unexpected or duplicate operation on {name}")
            if mode == "bodies":
                if name == "table_listings" and Path(args[-1]) != Path("../port-macos/seed/generated") / manifest[name][0]:
                    raise AssertionError("generated table source missing or checkout path leaked")
                if ("--lossy-casts" in args) != (name in {"x64_encode", "vector", "simplify"}):
                    raise AssertionError(f"wrong MIR cast policy for {name}")
                if name in bodies or args[index] != support / f"{name}.rtb":
                    raise AssertionError(f"wrong bodies for {name}")
                bodies[name] = args[index]
            elif mode == "object":
                deps = closure(manifest[name][1])
                if not (deps | {name}) <= bodies.keys() or "-O3" not in args or args[index] != support / f"{name}.object":
                    raise AssertionError(f"wrong optimization order or output for {name}")
                if args[index+1] != bodies[name] or Counter(args[index+2:]) != Counter(bodies[d] for d in deps):
                    raise AssertionError(f"wrong transitive bodies for {name}")
                # The precomputed library MIR lets even dependent library
                # objects optimize concurrently. A blocked scheduler fails.
                if jobs > 1 and name in {"core", "os"}:
                    barrier.wait()
                optimized.add(name)
            else:
                raise AssertionError(mode)

        with patch.object(bootstrap, "run", record), patch.object(
                bootstrap, "native_root", side_effect=lambda name, root, roots: root):
            objects = bootstrap.compiler_objects("seed", stage, stage / "roots", original, jobs, targets=targets)
        if optimized != selected or objects != [support / p.name if p.stem in selected else p for p in original]:
            raise AssertionError("wrong compiler link inputs")
        with patch.object(bootstrap, "run", side_effect=RuntimeError("O3 failed")):
            other = stage / "failure"
            other.mkdir()
            try:
                bootstrap.compiler_objects("seed", other, None, original, jobs, targets=targets)
            except RuntimeError as error:
                if str(error) != "O3 failed":
                    raise
            else:
                raise AssertionError("silently used a baseline object after O3 failed")
        print(f"{len(selected)} optimized dependencies, exact MIR closure and failure propagation checked")


def test_reuse_library():
    reuse = runpy.run_path(str(bootstrap.HERE / "install-cli.py"))["reuse_library"]
    with TemporaryDirectory() as directory:
        kit = Path(directory) / "kit"
        (kit / "mir").mkdir(parents=True)
        source = Path(directory) / "prior"
        folder = source / "optimized"
        folder.mkdir(parents=True)
        names = bootstrap.LIBRARY.split(",")
        for base, paths, manifest in (
                (kit, ["front", *(f"mir/{name}.rtb" for name in names)], "inputs"),
                (folder, [f"./{name}.object" for name in sorted(names)], "objects")):
            for name in paths:
                (base / name).write_text(name)
            (folder / manifest).write_bytes(subprocess.check_output(["sha256sum", *paths], cwd=base))
        reuse(kit, source)
        dest = kit / "optimized"
        for file in folder.iterdir():
            if (dest / file.name).read_bytes() != file.read_bytes():
                raise AssertionError("reused file differs")
        shutil.rmtree(dest)
        for path in [kit / "front", kit / "mir/std.rtb", folder / "core.object",
                     folder / "inputs", folder / "objects"]:
            original = path.read_bytes()
            path.write_bytes(original.splitlines(keepends=True)[0] if path.name in {"inputs", "objects"}
                             else bytes([original[0] ^ 1]) + original[1:])
            try:
                reuse(kit, source)
            except ValueError as error:
                if "mismatch" not in str(error):
                    raise
            else:
                raise AssertionError(f"accepted changed {path.name}")
            path.write_bytes(original)
            shutil.rmtree(dest)


def test_comparison():
    cli = runpy.run_path(str(bootstrap.HERE / "cli-build.py"))
    for library, foundations in ((False, False), (True, False), (False, True)):
        with TemporaryDirectory() as directory:
            prior = Path(directory) / "prior"
            current = Path(directory) / "current"
            for pattern in cli["outputs"](library, foundations):
                path = prior / pattern.replace("*", "sample")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"same" * 65536 + b"end")
            shutil.copytree(prior, current)
            cli["compare"](prior, current, library, foundations)
            cli["compact_stage"](prior, library, foundations)
            if not (prior / "rattle-compiler.elf").is_file():
                raise AssertionError("compressed the running compiler")
            def compare():
                cli["compare"](prior, current, library, foundations, compact=True)

            compare()
            item = current / "sample.rti"
            original = item.read_bytes()
            for changed in (original[:-1], original + b"!", original[:-1] + b"!", None):
                if changed is None:
                    item.unlink()
                else:
                    item.write_bytes(changed)
                try:
                    compare()
                except ValueError as error:
                    if "different" not in str(error):
                        raise
                else:
                    raise AssertionError("missed altered comparison input")
            item.write_bytes(original)
            compressed = prior / "sample.rti.gz"
            compressed.write_bytes(compressed.read_bytes()[:-1])
            try:
                compare()
            except (EOFError, OSError):
                pass
            else:
                raise AssertionError("accepted truncated archive")
    print("compressed, uncompressed and damaged comparisons checked")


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
            if name in {"compiler_source", "logic_hashes"} and Path(args[-1]).is_absolute():
                raise AssertionError(f"checkout path leaked into {name}")
            truncate = name in {"x64_encode", "vector", "simplify"}
            if truncate != ("--lossy-casts" in args):
                raise AssertionError(f"wrong cast mode for {name}")
            if truncate and args[args.index("--lossy-casts") + 1] != name:
                raise AssertionError("cast option names a different crate")
            invocations.append(name)

        with patch.object(bootstrap, "run", record), patch.object(
                bootstrap, "native_root", side_effect=lambda name, root, roots: root):
            files = bootstrap.build_crates("compiler", Path("out"), roots=Path("roots"), native=True, bundle=True,
                                           cli=True, jobs=jobs)
        if Counter(invocations) != Counter(path.stem for path in files):
            raise AssertionError("output list does not match build")
        if len(set(files)) != len(files):
            raise AssertionError("duplicate compilation")
        return files

    serial = order(1)
    if serial != order(3) or serial[-1].stem != "rattle":
        raise AssertionError("different link order")
    test_comparison()
    test_reuse_library()
    for targets in (bootstrap.FOUNDATIONS, bootstrap.BACKEND, bootstrap.OPTIMIZER, bootstrap.FULL, bootstrap.ALL, bootstrap.EVERYTHING):
        test_compiler_objects(serial, 1, targets)
        test_compiler_objects(serial, 3, targets)
    test_compiler_objects(serial, 3, ("table_listings", "x64_encode", "vector", "simplify"))
    print(f"{len(serial)} crates, identical link order, dependency and failure checks passed")


if __name__ == "__main__":
    main()
